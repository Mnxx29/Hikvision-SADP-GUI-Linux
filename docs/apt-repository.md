# Repositorio APT en GitHub Pages (`sudo apt update && sudo apt upgrade`)

Este proyecto incluye todo lo necesario para publicar un repositorio APT firmado en GitHub Pages (`gh-pages`), de modo que los equipos Ubuntu/Debian actualicen `hikvision-sadp-gui` automáticamente con:

```bash
sudo apt update && sudo apt upgrade
```

## 1. Configuración única (mantenedor)

1. **Generar el par de llaves GPG del repositorio** (desde Linux o Git Bash en Windows):

   ```bash
   bash packaging/setup-apt-gpg.sh
   ```

   Esto guarda únicamente la **llave pública** en `packaging/apt/hikvision-sadp-gui.gpg` (lista para subir al repositorio) y exporta la **llave privada** a un archivo temporal fuera del repositorio.

2. **Guardar la llave privada en GitHub Secrets:**
   - Ve a **Settings → Secrets and variables → Actions → New repository secret**.
   - Nombre: `APT_GPG_PRIVATE_KEY`
   - Valor: pega el contenido completo del archivo temporal generado (incluyendo `-----BEGIN PGP PRIVATE KEY BLOCK-----` y `-----END PGP PRIVATE KEY BLOCK-----`).
   - Borra el archivo temporal de tu disco.

3. **Hacer commit y push de la llave pública:**

   ```bash
   git add packaging/apt/hikvision-sadp-gui.gpg
   git commit -m "chore(apt): add APT repository public signing key"
   git push
   ```

   A partir de este momento, `packaging/build-deb.sh` incluirá automáticamente `/usr/share/keyrings/hikvision-sadp-gui.gpg` y `/etc/apt/sources.list.d/hikvision-sadp-gui.sources` dentro de cada `.deb`.

4. **Publicar la rama `gh-pages`:**
   - Publica un nuevo tag (`v1.0.6`, etc.), **o** ejecuta manualmente el workflow **Build and Release Packages** desde la pestaña **Actions** marcando `publish_apt = true`.
   - El workflow creará y actualizará automáticamente la rama `gh-pages`.

5. **Activar GitHub Pages:**
   - Ve a **Settings → Pages**.
   - En **Build and deployment → Source**, elige **Deploy from a branch**.
   - Selecciona la rama **`gh-pages`** y la carpeta **`/ (root)`**, luego guarda.

## 2. Instalar y actualizar en cualquier PC con Ubuntu

### Instalación directa desde el repositorio APT

```bash
curl -fsSL https://mnxx29.github.io/Hikvision-SADP-GUI-Linux/hikvision-sadp-gui.gpg | sudo tee /usr/share/keyrings/hikvision-sadp-gui.gpg >/dev/null
curl -fsSL https://mnxx29.github.io/Hikvision-SADP-GUI-Linux/hikvision-sadp-gui.sources | sudo tee /etc/apt/sources.list.d/hikvision-sadp-gui.sources >/dev/null
sudo apt update && sudo apt install -y hikvision-sadp-gui
```

### Actualizaciones futuras

Cada vez que publiques un nuevo tag `v*`, el workflow sube automáticamente el `.deb` al repositorio APT y firma `InRelease`/`Release.gpg`. En cualquier equipo configurado bastará con ejecutar:

```bash
sudo apt update && sudo apt upgrade
```

Al desinstalar con `sudo apt remove hikvision-sadp-gui`, el paquete limpia tanto `/etc/apt/sources.list.d/hikvision-sadp-gui.sources` como `/usr/share/keyrings/hikvision-sadp-gui.gpg`.
