# Movie prototype for Rigby

This prototype was built as an Open WebUI tool for Inkling. When enabled, ask Inkling to make a movie
with a brief and a duration of 1–5 whole minutes. It returns a movie ID while the
worker plans and renders the shots. Inkling acknowledges the job and ends its
turn. Ask about the movie ID for progress or to
cancel. The finished MP4 is attached to the original chat and appears in the
open conversation.

To open the movie on your own image, attach a PNG, JPEG, or WebP to your prompt
and ask Inkling to use it as the first frame. The image is center-cropped to the
movie's 1344×768 frame and kept with the editable project.

Each shot has a story beat and opening and ending states. Continuations inherit
the prior clip's final frame and same-scene cuts are built by editing the scene's
establishing frame. A new scene can reference the opening look for recurring
people and props.

Ask to retry a failed movie, shorten or regenerate a shot, or use one of your
uploaded audio files as a soundtrack. An edit makes a new cut. Ask to keep the
project to retain its editable shots beyond seven days. Open WebUI manages the
published cuts independently.

The worker lives in `/opt/rigby-movie` and is managed by
`rigby-movie.service`. Its queue and editable assets are in
`/home/openwebui/OpenWebUI/data/movie-projects`. Rigby recovery disables the worker.
Use `sudo docker logs rigby-movie-worker-1` to see worker activity when enabled.
