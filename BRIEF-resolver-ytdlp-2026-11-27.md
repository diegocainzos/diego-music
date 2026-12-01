# BRIEF — Resolver DiegoMusic: las canciones nuevas no resuelven

**Fecha:** 2026-11-27
**Repositorio:** `/root/diego-music` (rama `main`, commit `1180cd7`)
**Servicio afectado:** `resolver` (`ResolverService`, contenedor `diegomusic-resolver`, uvicorn :8080)
**Síntoma reportado:** las canciones ya cacheadas suenan; las nuevas devuelven error. Search/búsqueda sí funciona.

---

## 1. Diagnóstico (verificado, no teórico)

**El fallo NO está en la app ni en el VPS.** Está en la lista de *player clients* de YouTube
hardcodeada en el código, que ha dejado de funcionar porque YouTube forzó SABR en esos clientes.

### Reproducción end-to-end

```
POST /v1/audio/resolve  {"videoId":"4X4uckVyk9o"}
-> HTTP 422 {"detail":"No se pudo resolver una pista de audio compatible."}
```

Y el comando real de yt-dlp que ejecuta el resolver:

```
yt-dlp --skip-download -f 'bestaudio[ext=m4a][acodec^=mp4a]/bestaudio[ext=m4a]' \
  --extractor-args 'youtube:player_client=ios,web,mweb,web_embedded' \
  -- https://www.youtube.com/watch?v=dQw4w9WgXcQ
-> ERROR: [youtube] ...: Requested format is not available
   WARNING: Only images are available for download
```

### Por qué las cacheadas sí funcionan

`audio_cache` (5.0 GB, 758 ficheros) + `resolution_cache` sirven la pista sin invocar yt-dlp.
Solo las pistas NUEVAS llegan al camino roto. `/v1/search` usa `--flat-playlist` (no necesita
URL de formato), por eso sigue devolviendo resultados.

### Matriz de clientes (4 vídeos distintos, yt-dlp 2026.07.04 del contenedor)

```
cliente           resultado
ios               ✗ no URL   (configurado ahora)
web               ✗ no URL   (configurado ahora)
mweb              ✗ no URL   (configurado ahora)
web_embedded      ✗ no URL   (configurado ahora)
tv                ✗ no URL
web_safari        ✗ no URL
web_music         ✗ no URL
android_vr        ✓ 140/m4a + HTTP 206  <-- funciona
android_music     ✓ 140/m4a + HTTP 206  <-- funciona
default (sin --extractor-args)  ✓ 140/m4a + HTTP 206
```

Evidencia cruda del intento con los clientes actuales:

```
WARNING: [youtube] Some mweb client https formats have been skipped as they are missing a URL.
         YouTube may have enabled the SABR-only streaming experiment for the current session.
WARNING: [jsc] Error solving 2 challenge requests using "deno" provider:
         error: Uncaught (in promise) TypeError: a.addOnDisposeCallback is not a function
WARNING: [youtube] Signature solving failed / n challenge solving failed
```

Dos problemas independientes:
1. **Clientes muertos** (causa principal): `ios/web/mweb/web_embedded` ya no entregan URL de formato.
2. **yt-dlp desactualizado**: contenedor tiene `2026.07.04`; última publicada `2026.11.23` (>90 días).
   Además el solver JS (deno/EJS) da error; con `android_vr` no se necesita, así que no bloquea.

---

## 2. Dónde está el error (rutas exactas)

La cadena `youtube:player_client=ios,web,mweb,web_embedded` está repetida en **4 sitios**:

| Fichero | Línea | Uso |
|---|---|---|
| `ResolverService/app/resolver.py` | 283 | `_arguments()` — resolución de pista (camino crítico) |
| `ResolverService/app/resolver.py` | 121 | `search()` — búsqueda |
| `ResolverService/app/resolver.py` | 180 | `radio()` — radio |
| `ResolverService/app/audio_cache.py` | 180 | descarga/caché persistente M4A |

Y un test que fija el valor viejo:
- `ResolverService/tests/test_resolver.py:33` → `assert "youtube:player_client=ios,web,mweb,web_embedded" in arguments`

Versión de yt-dlp pinneada en:
- `ResolverService/requirements.txt` → `yt-dlp[default,curl-cffi,deno]==2026.7.4`

---

## 3. Fix propuesto (mínimo y verificado)

1. **Sustituir la lista de clientes** en los 4 sitios por una que funcione hoy:
   `youtube:player_client=android_vr,android_music,default`
   (los tres verificados arriba con HTTP 206). Evitar `--extractor-args` vacío; mantener el
   argumento explícito para que el test siga siendo determinista.
2. **Actualizar yt-dlp** en `requirements.txt` a `2026.11.23` y **rebuild** de la imagen
   (`docker compose build resolver && docker compose up -d resolver`).
3. **Actualizar el test** `test_resolver.py:33` al nuevo string.
4. **Añadir un test de regresión** que, dado un `video_id` real, verifique que el resolver
   produce una URL `*.googlevideo.com` con un `format_id` de audio m4a (mockeando el subproceso
   o marcado como `@pytest.mark.network`), para detectar la próxima vez que YouTube rompa clientes.
5. Opcional pero recomendado: hacer la lista de clientes **configurable** por env
   (`YTDLP_PLAYER_CLIENTS`, default `android_vr,android_music,default`) para poder reaccionar
   sin recompilar cuando YouTube rompa el próximo cliente. Nota: el contenedor tiene
   `read_only: true`, así que un `yt-dlp -U` en runtime no serviría; el path de actualización es
   rebuild de imagen (CI/CD ya existe: commits `1ff0839` y `f4f73ec`).

---

## 4. Verificación esperada tras el fix

```
POST /v1/audio/resolve {"videoId":"<id no cacheado>"}  -> 200
   { "streamURL": ".../v1/audio/stream/<token>", "cacheStatus": "miss" }
Segunda llamada misma id -> 200 con cacheStatus "disk" (caché persistente OK)
docker compose exec resolver yt-dlp --version  -> 2026.11.23
pytest ResolverService/tests  -> verde
```

---

## 5. Notas de operación

- No tocar `/root/diego-music` en producción sin pasar por git; el deploy es `git pull` +
  `pytest` + `docker compose up -d`.
- La caché (5 GB) está intacta y **no** hace falta borrarla: el fix solo afecta a resoluciones nuevas.
- `ResolverService/.env` tiene `SECRET_KEY` y `DIEGOMUSIC_API_TOKEN` (no versionar).
