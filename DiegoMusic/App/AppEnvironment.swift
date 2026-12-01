import Combine
import CoreData
import Foundation

@MainActor
final class AppEnvironment: ObservableObject {
    /// Referencia compartida débil para que la escena CarPlay (que el sistema
    /// instancia independientemente del ciclo SwiftUI) obtenga player/queue e
    /// inyecte su `configure(player:queue:)` (seam del cambio `carplay`).
    static weak var shared: AppEnvironment?

    @Published var authState: AuthState = .unauthenticated
    /// Estado de la configuración del resolutor y del token frente al VPS (ver `checkResolver()`).
    @Published private(set) var resolverCheck: ResolverCheck = .unchecked

    let youtubeService: any YouTubeDataServicing
    let queue: PlaybackQueue
    let library: LibraryStore
    let playbackSettings: PlaybackSettings
    let player: AudioPlayerCoordinator
    let resolverConfigured: Bool
    let downloadManager: OfflineDownloadManager
    let networkMonitor: NetworkMonitor
    let authClient: AuthClient
    let backendClient: BackendAPIClient
    let tokenManager: KeychainTokenManager
    private let resolverConfig: AudioResolverConfiguration?
    private let transport: any HTTPTransport
    private var cancellables = Set<AnyCancellable>()

    init(
        modelContext: NSManagedObjectContext,
        transport: any HTTPTransport = URLSessionTransport(),
        authClient: AuthClient? = nil,
        backendClient: BackendAPIClient? = nil,
        tokenManager: KeychainTokenManager? = nil
    ) {
        let library = LibraryStore(context: modelContext)
        let queue = PlaybackQueue()
        let playbackSettings = PlaybackSettings(libraryStore: library)

        let resolverConfig: AudioResolverConfiguration?
        var initialCheck = ResolverCheck.unchecked
        do {
            resolverConfig = try AudioResolverConfiguration.live()
        } catch {
            resolverConfig = nil
            initialCheck = .misconfigured(
                (error as? LocalizedError)?.errorDescription ?? "La configuración del servicio de audio no es válida."
            )
        }
        self.resolverConfig = resolverConfig
        self.transport = transport
        let resolver: any AudioStreamResolving
        if let resolverConfig {
            resolver = AudioResolverClient(configuration: resolverConfig, transport: transport)
            resolverConfigured = true
        } else {
            resolver = UnavailableAudioResolver()
            resolverConfigured = false
        }

        let baseURL = resolverConfig?.baseURL ?? URL(string: "http://localhost:8080")!
        let manager = tokenManager ?? KeychainTokenManager()
        self.tokenManager = manager
        self.authClient = authClient ?? AuthClient(baseURL: baseURL, transport: transport)
        self.backendClient = backendClient ?? BackendAPIClient(baseURL: baseURL, transport: transport)

        self.library = library
        self.queue = queue
        self.playbackSettings = playbackSettings
        self.downloadManager = OfflineDownloadManager(context: modelContext)
        self.networkMonitor = NetworkMonitor()
        youtubeService = YouTubeDataService(
            configuration: try? APIConfiguration.live(),
            resolverConfiguration: resolverConfig,
            transport: transport
        )
        player = AudioPlayerCoordinator(queue: queue, resolver: resolver, youtubeService: youtubeService)
        player.offlineManager = downloadManager
        player.positionPersister = { [weak playbackSettings] item, seconds in
            playbackSettings?.persist(item: item, seconds: seconds)
        }
        player.episodeRate = playbackSettings.podcastRate
        playbackSettings.$podcastRate
            .sink { [weak player] rate in
                player?.episodeRate = rate
            }
            .store(in: &cancellables)
        player.episodeProgressPersister = { [weak library] item, channelID, position, duration in
            try? library?.saveProgress(item: item, channelID: channelID, position: position, duration: duration)
        }
        if let restore = playbackSettings.restoreState {
            player.restorePlayback(to: restore.item, at: restore.seconds)
        }
        player.onTrackStarted = { [weak self] item in self?.recordPlay(item) }
        resolverCheck = initialCheck
        Self.shared = self

        // Configurar sincronización en tiempo real desde LibraryStore hacia el Backend
        setupRealtimeLibrarySync(library: library, tokenManager: manager, backendClient: self.backendClient)

        Task { @MainActor [weak self] in await self?.checkResolver() }
        Task { @MainActor [library] in
            await checkInitialAuthState()
            seedDefaultShowsIfNeeded(store: library)
        }
    }

    private func setupRealtimeLibrarySync(
        library: LibraryStore,
        tokenManager: KeychainTokenManager,
        backendClient: BackendAPIClient
    ) {
        library.onFavoriteToggled = { [weak self] item, isFav in
            guard let self, let token = tokenManager.getToken(), self.authState.isAuthenticated else { return }
            Task {
                if isFav {
                    _ = try? await backendClient.addFavorite(
                        token: token,
                        entityType: "track",
                        youtubeVideoId: item.id,
                        title: item.title,
                        channelTitle: item.channelTitle,
                        thumbnailUrl: item.thumbnailURL?.absoluteString,
                        durationSeconds: item.durationSeconds
                    )
                } else {
                    _ = try? await backendClient.removeFavorite(
                        token: token,
                        entityType: "track",
                        entityIdentifier: item.id
                    )
                }
            }
        }

        library.onTrackAddedToPlaylist = { [weak self] item, playlist in
            guard let self, let token = tokenManager.getToken(), self.authState.isAuthenticated else { return }
            enqueueSync {
                do {
                    let remoteID = try await self.remotePlaylistID(for: playlist)
                    _ = try await backendClient.addTrackToPlaylist(
                        token: token,
                        playlistID: remoteID,
                        youtubeVideoId: item.id,
                        title: item.title,
                        channelTitle: item.channelTitle,
                        thumbnailUrl: item.thumbnailURL?.absoluteString,
                        durationSeconds: item.durationSeconds,
                        order: nil
                    )
                } catch {
                    print("Error sincronizando adición de canción a playlist en backend: \(error)")
                }
            }
        }

        library.onTrackRemovedFromPlaylist = { [weak self] entry, playlist in
            guard let self, let token = tokenManager.getToken(), self.authState.isAuthenticated else { return }
            enqueueSync {
                do {
                    let remoteID = try await self.remotePlaylistID(for: playlist)
                    try await backendClient.removeTrackFromPlaylist(
                        token: token,
                        playlistID: remoteID,
                        trackIdentifier: entry.videoID
                    )
                } catch {
                    print("Error sincronizando eliminación de canción de playlist en backend: \(error)")
                }
            }
        }

        library.onPlaylistCreated = { [weak self] playlist in
            guard let self, self.authState.isAuthenticated else { return }
            enqueueSync { _ = try? await self.remotePlaylistID(for: playlist) }
        }

        library.onPlaylistDeleted = { [weak self] playlist in
            guard let self, let token = tokenManager.getToken(), self.authState.isAuthenticated,
                  let remoteID = playlist.remoteID else { return }
            enqueueSync { try? await backendClient.deletePlaylist(token: token, playlistID: remoteID) }
        }
    }

    private var syncTail: Task<Void, Never>?

    /// Ejecuta las escrituras de playlists en orden: así N altas seguidas no crean N playlists ni comparten posición.
    private func enqueueSync(_ operation: @escaping @MainActor () async -> Void) {
        let previous = syncTail
        syncTail = Task { await previous?.value; await operation() }
    }

    /// Id de servidor de la playlist: el guardado, o el devuelto por `createPlaylist` (idempotente por nombre).
    func remotePlaylistID(for playlist: LocalPlaylist) async throws -> Int {
        // El callback recibe una copia; el id puede haberse guardado después. Si ya se borró, no se crea.
        guard let playlist = library.playlists.first(where: { $0.id == playlist.id }) else { throw CancellationError() }
        if let id = playlist.remoteID { return id }
        guard let token = tokenManager.getToken() else { throw URLError(.userAuthenticationRequired) }
        let remote = try await backendClient.createPlaylist(token: token, name: playlist.name, description: nil, isPublic: false)
        guard library.playlists.contains(where: { $0.id == playlist.id }) else {
            // Borrada mientras se creaba: no dejar una huérfana en el servidor.
            try? await backendClient.deletePlaylist(token: token, playlistID: remote.id)
            throw CancellationError()
        }
        library.setRemoteID(remote.id, for: playlist)
        return remote.id
    }

    /// Renombra en el servidor; lanza si el nombre ya existe (409) para que la UI conserve el nombre local.
    func renameRemotePlaylist(_ playlist: LocalPlaylist, to name: String) async throws {
        guard authState.isAuthenticated, let token = tokenManager.getToken() else { return }
        let remoteID = try await remotePlaylistID(for: playlist)
        try await backendClient.renamePlaylist(token: token, playlistID: remoteID, name: name)
    }

    /// Historial local + backend de toda pista de música que empieza a sonar.
    private func recordPlay(_ item: MediaItem) {
        if library.history.first?.id == item.id { return }
        if playbackSettings.historyEnabled {
            try? library.addHistory(item)
        }
        if let token = tokenManager.getToken(), authState.isAuthenticated {
            Task {
                _ = try? await backendClient.recordPlayHistory(
                    token: token,
                    youtubeVideoId: item.id,
                    title: item.title,
                    channelTitle: item.channelTitle,
                    thumbnailUrl: item.thumbnailURL?.absoluteString,
                    durationSeconds: item.durationSeconds,
                    playedSeconds: 0
                )
            }
        }
    }

    func play(_ item: MediaItem) {
        player.select(item, autoRadio: true)
    }

    func playEpisode(_ item: MediaItem, channelID: String) {
        let savedProgress = library.progress(videoID: item.id)
        let resumeSeconds: Double?
        if let savedProgress, !savedProgress.finished, savedProgress.position > 0 {
            resumeSeconds = savedProgress.position
        } else {
            resumeSeconds = nil
        }
        player.playEpisode(item, channelID: channelID, resumeAt: resumeSeconds)
    }

    /// Reemplaza la cola activa por la lista completa dada y comienza la reproducción en `index`.
    func playQueue(_ items: [MediaItem], startingAt index: Int = 0) {
        guard !items.isEmpty else { return }
        let validIndex = items.indices.contains(index) ? index : 0
        queue.replaceQueue(items: items, startIndex: validIndex)
        if let current = queue.current {
            player.select(current)
        }
    }

    // MARK: - Verificación del resolutor

    /// Comprueba que el VPS acepta el token compilado, sin exponerlo. Se llama al arrancar y tras iniciar sesión.
    func checkResolver() async {
        guard let resolverConfig else { return }  // `.misconfigured` ya fijado en init
        let result = await AudioResolverClient.verifyCredential(configuration: resolverConfig, transport: transport)
        // Sin red no se pisa un resultado concluyente anterior.
        if result == .unreachable, resolverCheck == .ok || resolverCheck == .tokenRejected { return }
        resolverCheck = result
    }

    // MARK: - Autenticación y Sincronización Backend

    func checkInitialAuthState() async {
        guard let token = tokenManager.getToken(), !token.isEmpty else {
            authState = .unauthenticated
            return
        }
        authState = .loading
        do {
            let user = try await authClient.fetchMe(token: token)
            authState = .authenticated(user)
            await syncAllUserDataWithBackend()
        } catch {
            tokenManager.deleteToken()
            library.clearAllUserData()
            authState = .unauthenticated
        }
    }

    func login(email: String, password: String) async throws {
        authState = .loading
        do {
            let response = try await authClient.login(email: email, password: password)
            try tokenManager.saveToken(response.accessToken)
            let user = try await authClient.fetchMe(token: response.accessToken)
            authState = .authenticated(user)
            Task { await checkResolver() }
            await syncAllUserDataWithBackend()
        } catch {
            authState = .unauthenticated
            throw error
        }
    }

    func register(email: String, password: String, fullName: String?) async throws {
        authState = .loading
        do {
            let response = try await authClient.register(email: email, password: password, fullName: fullName)
            try tokenManager.saveToken(response.accessToken)
            let user = try await authClient.fetchMe(token: response.accessToken)
            authState = .authenticated(user)
            Task { await checkResolver() }
            await syncAllUserDataWithBackend()
        } catch {
            authState = .unauthenticated
            throw error
        }
    }

    func logout() {
        tokenManager.deleteToken()
        library.clearAllUserData()
        authState = .unauthenticated
    }

    // MARK: - Sincronización Total de Actividad

    func syncAllUserDataWithBackend() async {
        guard let token = tokenManager.getToken(), authState.isAuthenticated else { return }
        do {
            // 1. Purgar caché local previa para aislar sesión limpia (los podcasts no están en el backend)
            library.clearAllUserData(keepingPodcasts: true)

            // 2. Sincronizar Favoritos desde el backend
            if let remoteFavs = try? await backendClient.fetchFavorites(token: token, entityType: "track") {
                for fav in remoteFavs {
                    if let track = fav.track {
                        let videoID = track.youtubeVideoId ?? "\(track.id)"
                        let title = track.title
                        let channel = track.artist?.name ?? ""
                        let thumb = track.album?.coverURL
                        try? library.importFavorite(videoID: videoID, title: title, channelTitle: channel, thumbnailURLString: thumb)
                    }
                }
            }

            // 3. Sincronizar Playlists y sus pistas desde el backend
            if let remotePlaylists = try? await backendClient.fetchMyPlaylists(token: token) {
                for remote in remotePlaylists {
                    let detailed = (try? await backendClient.fetchPlaylist(token: token, playlistID: remote.id)) ?? remote
                    let entries = detailed.tracks.map { pt in
                        (
                            videoID: pt.track?.youtubeVideoId ?? "\(pt.trackId)",
                            title: pt.track?.title ?? "",
                            channelTitle: pt.track?.artist?.name ?? "",
                            thumbnailURLString: pt.track?.album?.coverURL
                        )
                    }
                    try? library.importPlaylist(remoteID: remote.id, name: remote.name, entries: entries)
                }
            }

            // 4. Sincronizar Historial de reproducción desde el backend
            if let remoteHistory = try? await backendClient.fetchPlayHistory(token: token, limit: 50, offset: 0) {
                let now = Date.now
                for (index, hist) in remoteHistory.enumerated() {
                    if let track = hist.track {
                        let videoID = track.youtubeVideoId ?? "\(track.id)"
                        let title = track.title
                        let channel = track.artist?.name ?? ""
                        let thumb = track.album?.coverURL
                        try? library.importHistory(videoID: videoID, title: title, channelTitle: channel, thumbnailURLString: thumb, playedAt: now.addingTimeInterval(-Double(index)))
                    }
                }
            }
        } catch {
            print("Error durante la sincronización total del usuario: \(error)")
        }
    }
}
