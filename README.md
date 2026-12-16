# PS5 Save Sync — prototipo 0.1
Interfaz local en español para el Beelink (ZimaOS). No incorpora ni modifica código de Garlic en esta versión. Las transferencias reales y la conversión siguen siendo manuales, guiadas mediante pasos; el progreso refleja confirmaciones del usuario, no telemetría de la consola. No se conecta a PSN, no hace restauraciones destructivas ni automatiza la autorización física.

## Ejecutar
1. Clona el repositorio con `git clone https://github.com/Nic0t1ne/Ps5-save-sync.git`, entra en la carpeta y copia `.env.example` a `.env`.
2. Edita `.env`: define una contraseña larga y única y la IP LAN del Beelink en `BIND_IP` (o conserva 127.0.0.1 para probar localmente).
3. Ejecuta `docker compose up -d --build`. Abre `http://IP-DEL-BEELINK:8080` desde Safari, usuario `admin` y tu contraseña. HTTP básico no cifra la contraseña: utiliza únicamente una LAN privada y confiable; no publiques el puerto a Internet. Para uso sostenido, configura HTTPS.
4. Registra IP, ID del título y referencia de usuario de ambas consolas. No se piden credenciales de PSN.
5. Elige dirección de transferencia. Sigue las instrucciones; en el paso de respaldo selecciona un archivo exportado por Garlic. Se almacena de forma permanente con SHA-256 y no se sobrescribe. El archivo se guarda con extensión .bin, sin modificar sus bytes. La copia no prueba que el juego pueda cargarla.
6. La comprobación SaveMgr consulta `/api/cloud/status` de la IP privada configurada, en el puerto 8082. No instala ni ejecuta payloads automáticamente. Consulta la guía del proyecto para iniciar el servicio con una versión compatible de tu consola.

Para recuperar los archivos de respaldo desde el volumen, usa `docker compose cp save-sync:/data/backups ./respaldos`. No ejecutes `docker compose down -v` si quieres conservar el historial y los archivos. El límite inicial es 512 MiB por archivo. Un respaldo de origen no sustituye al respaldo independiente de destino.

## Integración pendiente
- GarlicTransfer: https://github.com/earthonion/GarlicTransfer — perfiles por host y backend Python, sesiones autorizadas por la consola. Su documentación advierte que Upload puede requerir retirar saves existentes. Mantener las confirmaciones y comprobar respaldo de destino antes de cualquier escritura. El upstream indica GPL-3.0; revisar licencias y respetarlas si se incorpora código.
- Garlic SaveMgr: https://github.com/earthonion/garlic-savemgr/ — interfaz web y API de backups; validar versión, respuesta real y compatibilidad 13.60. No confundir SaveMgr con el worker local de GarlicTransfer.
- Próximo incremento: adaptadores a versiones fijadas y verificadas, lectura de inventario y metadatos, prueba de exportación no destructiva, selección explícita de cuenta y región, validación de conversión con partida desechable, y después restauración con respaldo de destino y confirmación. No asumir que modificar un ID garantiza la conversión.
- Sin pruebas sobre hardware todavía. Docker tampoco se ha ejecutado en el Beelink. La app usa Python estándar sin dependencias de terceros.
