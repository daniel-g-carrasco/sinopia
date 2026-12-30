# Decodifica video nell'immagine Sinopia

`install-image.sh RADICE_IMMAGINE FFmpeg_ABI_61` prepara una radice offline.
Dalla consegna R10, il secondo argomento è `ffmpeg/61`. L'installatore copia
la regola udev del nodo 5 e il file `environment.d` che imposta
`FLATPAK_GL_DRIVERS=xclipse:default` per le nuove sessioni. Genera gli override
**di sistema per applicazione** di Firefox e ungoogled Chromium con
`VK_DRIVER_FILES` e `DRIRC_CONFIGDIR`. Firefox vede le tre librerie ABI 61
tramite una sola cartella in sola lettura in `/var/lib/sinopia/ffmpeg/61`.
Gli override preesistenti diversi richiedono un'integrazione manuale. I due
pacchetti Flathub verificati dichiarano già `devices=all`.

Includere nella stessa installazione Flatpak dell'immagine i bundle arm64
`org.freedesktop.Platform.GL.xclipse` delle versioni dei runtime usati
(25.08 per Firefox 162 e 26.08 per ungoogled Chromium 159 alla verifica).
I bundle si preparano con `gpu/flatpak-gl.sh`. L'installatore offline copia
solo configurazione e FFmpeg. Il banco usa le estensioni già installate.
Dopo l'avvio controllare `flatpak --gl-drivers` come utente grafico e che il
file ICD esista dentro ciascun sandbox.

I profili del banco prendono le preferenze Firefox da `firefox-user.js`.
Per una distribuzione che gestisce il profilo Firefox, integrare quelle
preferenze nel profilo o nella sua policy. Chromium usa
`chromium-v4l2.flags` per gli avvii di prova su un profilo temporaneo.
`--password-store=basic` appartiene al banco con profilo temporaneo.

Sul tablet R09 ha dimostrato H.264 720p fisso con i due Flatpak avviati con
queste impostazioni, oltre a GNOME Web sul 6. La configurazione permanente,
i successivi aggiornamenti di runtime, HEVC, VP9, pause, seek e layout
non sono stati confermati da quella prova.
