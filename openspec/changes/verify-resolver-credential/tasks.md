## 1. Servidor

- [x] 1.1 `GET /v1/audio/ping` con `require_api_token`; responde 204 o 401
- [x] 1.2 Prueba: token válido 204, token incorrecto o ausente 401, sin llamar al resolutor

## 2. Cliente

- [x] 2.1 `ResolverCheck` y `AudioResolverClient.verifyCredential`
- [x] 2.2 `AppEnvironment.checkResolver()` al arrancar y tras login o registro
- [x] 2.3 Avisos en Ajustes, `AuthGateView` y `LoginView`
- [x] 2.4 Errores del reproductor con categoría, visibles en el mini-player, el reproductor ampliado y el toast
- [x] 2.5 Pruebas de ping, avisos y formato de errores

## 3. Configuración

- [x] 3.1 Renombrar a `DIEGOMUSIC_API_TOKEN`, con el alias antiguo y su aviso
- [x] 3.2 `generate-secrets.sh` más estricto y fase de compilación en `project.yml`
- [x] 3.3 Tabla de variables en el README
- [ ] 3.4 Regenerar `DiegoMusic.xcodeproj` en el Mac y ejecutar los `xcodebuild` de AGENTS.md
