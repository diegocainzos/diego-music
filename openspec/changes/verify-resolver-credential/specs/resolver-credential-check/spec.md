## ADDED Requirements

### Requirement: Comprobación de credencial del resolutor
El servicio SHALL exponer `GET /v1/audio/ping`, que responde 204 si el bearer es válido y 401 si no lo es, sin invocar `yt-dlp`. La app SHALL llamarlo al arrancar y tras iniciar sesión sin bloquear la interfaz y SHALL mostrar un aviso accionable cuando la configuración local es inválida o el token es rechazado, sin revelar nunca su valor.

#### Scenario: Token que no coincide
- **WHEN** la app arranca con un token que el VPS rechaza (401)
- **THEN** Ajustes, la pantalla de acceso y el login muestran que el token no coincide con el servidor y cómo regenerar `Config/Secrets.xcconfig`

#### Scenario: Sin red
- **WHEN** el ping no obtiene respuesta
- **THEN** la app no bloquea, no muestra un aviso de configuración y no sustituye un resultado concluyente anterior

#### Scenario: Configuración ausente
- **WHEN** la URL o el token compilados faltan o no son válidos
- **THEN** la app muestra el aviso de configuración pendiente sin necesidad de reproducir

### Requirement: Errores de reproducción visibles y categorizados
Todo fallo del reproductor SHALL mostrarse en el mini-player y en el reproductor ampliado con su categoría delante (por ejemplo, `CREDENCIAL RECHAZADA`, `NO CONFIGURADO` o `RECHAZADA POR EL VPS`), con mensajes saneados que no contengan tokens ni URLs.

#### Scenario: Credencial rechazada al reproducir
- **WHEN** `resolve` devuelve 401
- **THEN** el reproductor muestra un mensaje que empieza por «CREDENCIAL RECHAZADA:» y no contiene el token

### Requirement: Nombre único y validación del token en compilación
La credencial SHALL llamarse `DIEGOMUSIC_API_TOKEN` en cliente y servidor. La generación de `Config/Secrets.xcconfig` SHALL fallar con un mensaje claro si falta `YOUTUBE_DATA_KEY`, `AUDIO_RESOLVER_BASE_URL` o `DIEGOMUSIC_API_TOKEN`, si un valor conserva un placeholder o si el formato es inválido. El nombre antiguo SHALL aceptarse como alias, con un aviso.

#### Scenario: Placeholder en la compilación
- **WHEN** se compila el target DiegoMusic con `Config/Secrets.xcconfig` ausente o con valores de ejemplo fuera de CI
- **THEN** la fase «Verificar Secrets.xcconfig» aborta la compilación indicando la variable sin imprimir su valor
