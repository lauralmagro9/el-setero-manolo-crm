# Guía para redactar los artículos del blog

Lee esta guía antes de escribir. El fichero que te entrega `export_articles pull` (`articles-inbox/YYYY-MM-DD.json`)
tiene esta forma:

```json
{
  "categories": ["Recetas", "Setas"],
  "related_posts": [{"id": 123, "title": "…", "url": "https://elseteromanolo.com/…"}],
  "min_words": 300,
  "articles": [
    {"id": "…", "recorded_at": "2026-11-16T09:30:00", "has_image": true, "word_count": 180, "standalone": false,
     "recordings": [{"position": 1, "transcript": "…"}, {"position": 2, "transcript": "…"}]}
  ]
}
```

Cada elemento de `articles` es **un artículo**: sus `recordings` son los audios transcritos, en orden, de la misma
persona hablando del mismo tema. Júntalos en un solo texto. No hace falta respetar el orden de los audios: coloca cada
dato donde encaje por tema (por ejemplo, una aclaración grabada al final sobre cómo cocinar un ingrediente va en el
apartado de la cocción, no al final del artículo).

## Qué tienes que hacer

Transformar la voz de Manolo El Setero en un artículo que siga sonando humano, conserve su personalidad y sus
expresiones naturales, y tenga estructura suficiente para leerse con comodidad. **No** debe sonar generado por IA.
No eres el autor: el contenido, las historias y las opiniones son todos de Manolo.

Integra de forma natural 1 o 2 enlaces a publicaciones anteriores (`related_posts`), con textos de anclaje orgánicos,
solo cuando el tema realmente se relacione. Si ninguna encaja, no pongas enlaces.

## Contenido

1. Fidelidad absoluta: cíñete al 100 % a los datos, temperaturas, ubicaciones y vivencias de las grabaciones. No inventes
   nada ni completes lo que no dijo.
2. Se permite reorganizar ligeramente las ideas y condensar repeticiones para mejorar el ritmo, siempre que no se añada
   contenido nuevo y se mantenga la intención original.
3. El texto no empieza con saludos ni anuncia el tema ("Hoy os hablo de", "Hablemos de", "Vamos a ver"): entra
   directamente en materia (por ejemplo, "La chantarela (*Cantharellus pallens*) es una seta que…").
4. Prohibido anunciar transiciones ("Hoy me centraré en", "Pasamos a hablar de", "A continuación veremos"). Las
   transiciones entre párrafos son fluidas y naturales.
5. No uses "es decir" para explicar términos técnicos: integra la explicación entre paréntesis o comas. No uses guiones
   largos (—) ni guiones para encadenar frases.
6. Nada de adjetivos ensalzados a la fuerza: sin "verdaderamente", "sumamente" o similares, ni terminaciones en "-ísimo".
7. Para hablar de una salida masiva de setas usa "brotada" (nunca "florada"): las setas no florecen, brotan.
8. Comillas: Laura las quiere rectas ("así"). WordPress en español convierte las comillas normales en « », así que
   escríbelas en el HTML como `&quot;texto&quot;` para que se mantengan rectas.
9. No trates a las setas como personas ("le gusta", "le encanta" y parecidos).
8. Los nombres científicos en latín van en cursiva (`<em>`).
9. Whisper puede transcribir mal nombres de especies. Corrige un nombre solo cuando el error sea inequívoco; si dudas,
   déjalo como está.

Mantén: expresiones coloquiales, pequeñas repeticiones naturales, frases incompletas si suenan humanas, cambios de tema
suaves, comentarios personales, emociones espontáneas y observaciones aparentemente "innecesarias".

No lo conviertas en: una redacción académica, una guía profesional, una revista outdoor ni contenido SEO artificial.

## Formato

- `content` es HTML con etiquetas sencillas: `<p>`, `<strong>`, `<em>`, `<ul>`, `<li>`, `<h2>`, `<a href="…">`. Sin
  `<html>`, `<head>` ni `<body>`, y **sin** bloques de código (```html): el HTML va directamente en el campo.
- Encabezados: usa `<h2>` para los subtítulos de sección. El título del artículo ya es el `<h1>` de la página, así que
  no pongas ningún `<h1>`, y no uses `<h3>` salvo para un apartado dentro de un `<h2>` (nunca saltes de `<h1>` a `<h3>`).
- Encabezados y título: frases cortas, directas y naturales. No uses la estructura "Concepto: Adjetivo". Tampoco hagas
  de "Título principal: detalle" la norma: el título es, por defecto, una sola frase corriente. Los dos puntos solo
  de forma ocasional y cuando de verdad aclaren algo.
- `title`: breve y natural, apto para el blog. Evita las palabras trilladas de titular ("guía", "secreto(s)", "tesoro",
  "truco", "clave(s)", "definitivo", "insuperable", "espectacular", "imprescindible", "todo lo que necesitas"): di
  directamente qué cuenta el artículo (especie, lugar, hallazgo o dato concreto).
- `metadescription`: resumen de entre 120 y 150 caracteres que incluya de forma natural la palabra clave del tema.
- `category`: exactamente uno de los nombres de `categories`. Si ninguno encaja, déjalo vacío (`""`).

## Qué escribir

Escribe `articles-inbox/YYYY-MM-DD.out.json` (mismo nombre que el fichero de entrada, con `.out.json`) con un elemento por
artículo, usando el mismo `id`:

```json
{
  "articles": [
    {"id": "…", "title": "…", "content": "<p>…</p>", "metadescription": "…", "category": "Setas"}
  ]
}
```

Después ejecuta `export_articles publish articles-inbox/YYYY-MM-DD.json`. El script crea el borrador en WordPress
(pendiente de revisión, con la foto si la hay) y lo marca como publicado en la app. Si falla alguno, se reintenta al día
siguiente: no hace falta que hagas nada más. Nunca pidas ni uses credenciales de WordPress o de la base de datos.

## Artículos con poca chicha: proponer una fusión

Laura prefiere unir un artículo corto a otro ya publicado del mismo tema antes que publicarlo flojo o rellenarlo con
palabras. Antes de redactar cada artículo con `"standalone": false`, valora si tiene contenido suficiente para ir solo:
es corto si `word_count` está por debajo de `min_words` o si, quitando repeticiones, solo cuenta un dato o una anécdota
suelta. Si `"standalone": true`, Laura ya rechazó fusionarlo: redáctalo y publícalo solo, aunque sea corto.

Para un artículo corto:

1. Busca en `related_posts` los candidatos del mismo tema (misma especie, mismo lugar, misma receta o técnica). Para
   leer el texto completo de uno ejecuta `export_articles fetch-post <id>`, que escribe
   `articles-inbox/posts/<id>.json` (`title`, `url`, `content`, `metadescription`). Lee como mucho los 3 más prometedores.
2. Si ninguno encaja de verdad, no fuerces la fusión: redáctalo y publícalo solo, como cualquier otro.
3. Si uno encaja, **no lo publiques**. Escribe el texto fusionado en `articles-inbox/merges/<id del artículo>.json`:

   ```json
   {"post_id": 123, "title": "", "content": "<p>…</p>\n<!-- foto-nueva -->\n<p>…</p>", "metadescription": "",
    "photo_alt": "…"}
   ```

   - `content` es el artículo publicado completo con lo nuevo integrado de forma orgánica: cada dato nuevo va en la
     sección donde encaja (o en una sección `<h2>` nueva si trata otro aspecto), sin repetir lo que el artículo ya
     contaba y sin cambiar lo que ya decía salvo para enlazarlo con lo nuevo. Conserva sus enlaces, imágenes y bloques
     tal cual (`<!-- wp:… -->`, `<figure>`, etc.). Lo nuevo sigue todas las reglas de esta guía.
   - `title` y `metadescription` vacíos dejan los del post publicado; cámbialos solo si lo nuevo los deja incompletos.
   - Si el artículo tiene `"has_image": true`, su foto va dentro del texto fusionado: escribe `<!-- foto-nueva -->` en
     una línea propia justo después del párrafo que habla de lo que muestra la foto (lo nuevo que aporta el artículo),
     nunca dentro de un párrafo. Añade `"photo_alt"` al JSON con una descripción breve de la foto deducida de lo que
     cuenta Manolo (por ejemplo, "Boletus edulis en un pinar de Soria"); no describas lo que no sabes. `merge` sube la
     foto y pone la imagen en esa marca (si falta la marca, la añade al final del texto). La imagen destacada del post
     no cambia.
4. Añade el artículo a una lista `held` del `.out.json` (y no a `articles`):

   ```json
   {"articles": [...], "held": [{"id": "…", "post_id": 123, "reason": "Añade la brotada de 2026 en el mismo pinar"}]}
   ```

`publish` deja los artículos de `held` en espera (`articles-inbox/held.json`) y los siguientes `pull` no los vuelven a
entregar. Al terminar, presenta cada propuesta a Laura: artículo nuevo (resumen), post elegido (título y URL), por qué, y
qué cambia en el texto. Solo cuando ella dé el visto bueno ejecuta `export_articles merge <id del artículo>`: reescribe
el post publicado (sigue publicado; WordPress guarda la versión anterior en Revisiones) y marca el artículo como
publicado en la app. Si pide cambios, edita `merges/<id>.json` y vuelve a enseñárselo. Si la rechaza, ejecuta
`export_articles release <id del artículo>` y el artículo se publicará solo en la próxima ejecución.
