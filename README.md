# Walters Edge – servidor gratuito

Una página web (`docs/`) que se alimenta sola de un actualizador (`scripts/fetch.py`) que corre gratis en GitHub Actions cada 30 minutos.
No hay servidor que pagar ni mantener: GitHub ejecuta el script, guarda `docs/data/slate.json` y GitHub Pages sirve la página.

## Qué descarga y calcula
| Dato | Fuente | Clave |
|---|---|---|
| Calendario (NFL, NBA, MLB, 5 ligas de fútbol + Champions) | ESPN (API pública no documentada) | no |
| Resultados de la temporada → **power ratings** y ventaja de local | ESPN + cálculo propio (mínimos cuadrados) | no |
| Cuotas (línea y probabilidades) | ESPN | no |
| Lesionados NFL / NBA / MLB | ESPN | no |
| Clima por estadio | Open-Meteo | no |
| Mejores líneas de varias casas (NFL y NBA) | The Odds API | opcional, gratis (500 créditos/mes) |

La página aplica el método Walters: línea propia vs mercado, ajustes por lesiones, viaje, descanso y clima, números clave, y 1–3 unidades.

## Puesta en marcha (≈ 10 minutos)
1. Crea una cuenta en github.com y un repositorio **público** llamado `walters-edge` (público = Actions gratis sin límite).
2. Sube todo el contenido de esta carpeta al repositorio, **incluida la carpeta oculta `.github`**. Desde el móvil es más fácil crear el archivo a mano: *Add file → Create new file*, nombre `.github/workflows/update.yml`, y pegar el contenido.
3. *Settings → Pages*: Source = `Deploy from a branch`, Branch = `main`, carpeta `/docs`.
4. *Settings → Actions → General → Workflow permissions*: **Read and write permissions**.
5. Pestaña *Actions → Actualizar datos → Run workflow*. La primera vez descarga toda la temporada (unos minutos). Después corre sola cada 30 min.
6. Tu sitio queda en `https://TU_USUARIO.github.io/walters-edge/`.
7. (Opcional) Clave gratis en the-odds-api.com → *Settings → Secrets and variables → Actions → New secret* con nombre `ODDS_API_KEY`.
8. (Opcional) Si no estás en La Habana, cambia `TZ_OFFSET` en `.github/workflows/update.yml`.

## Límites que debes conocer
- **ESPN no tiene API oficial**: puede cambiar o bloquear sin aviso. Úsala solo para proyecto personal. Si falla, la página sigue mostrando los últimos datos guardados.
- **El script no se ha probado contra los servidores reales** (se probó con respuestas simuladas). La primera ejecución puede mostrar avisos en el log de Actions; si algún campo de ESPN tiene otro formato, ese dato queda vacío y la página lo marca como incompleto.
- **Lesionados**: ESPN no trae la importancia del jugador. Por defecto el QB de NFL pesa mucho y el resto pesa poco; añade estrellas en `config.json`. Además, una baja larga ya está reflejada en el mercado y en los resultados recientes, así que puede contarse dos veces.
- **Fútbol**: sin lesionados ni distancia de viaje automáticos; las cuotas de 1X2 se convierten a una línea de goles estimada.
- **GitHub desactiva los workflows programados** tras 60 días sin actividad en el repositorio: si deja de actualizarse, reactívalo en la pestaña Actions.
- Ninguna fórmula garantiza ganancias. Apuesta solo dinero que puedas perder y donde sea legal.

## Probar en local
`python scripts/fetch.py` (solo biblioteca estándar) y abre `docs/index.html` con un servidor estático (`python -m http.server -d docs`).


## Top 5 del Día (novedades)
- `docs/top5.js`: selector del Top 5 (Delta > 0, edge ≥ 3 %, confianza 0-100, diversificación 2/sport · 1/liga · 2/mercado, unidades por Delta), mercados hándicap, moneyline y totales, detalle de partido (últimos 10 con filtro local/visitante, H2H filtrable, tendencias con fuente y fecha, razonamiento) y historial de versiones en el navegador.
- `scripts/fetch.py` ahora también publica la línea de totales (`ou`), nº de casas (`nb`) y `meta.inj_ok` (si el feed de lesiones respondió).
- Límites: xG, córners y tarjetas no existen en el feed gratuito de ESPN (se muestran como "—"); lesiones de fútbol no disponibles; el H2H solo cubre la temporada cargada; el historial y la estabilidad del Delta se guardan en el navegador de cada usuario (GitHub Pages no puede escribir datos).
