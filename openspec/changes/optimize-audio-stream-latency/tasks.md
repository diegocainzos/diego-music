# Tasks: Optimización de Latencia Inicial de Audio

- [x] 1. Modificar `POST /v1/audio/resolve` en `ResolverService/app/main.py` para responder de forma inmediata agendando la descarga <!-- id: 1-fast-resolve -->
- [x] 2. Ajustar `proxy_audio` en `ResolverService/app/main.py` para manejar la espera y entrega atómica desde `PersistentAudioCache` <!-- id: 2-stream-wait-download -->
- [x] 3. Actualizar pruebas unitarias en `ResolverService/tests/` <!-- id: 3-unit-tests -->
- [x] 4. Validar suites completas de pruebas (`./scripts/validate-resolver.sh` y comprobación de secretos) <!-- id: 4-validate -->
- [x] 5. Reconstruir contenedor Docker y verificar latencia y funcionamiento en producción <!-- id: 5-deploy-and-verify -->
