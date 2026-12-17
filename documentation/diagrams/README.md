# Diagrams

`*.mmd` are the Mermaid sources, `*.png` the rendered images used in the documentation.
After changing a source, render it again and commit both:

```
mkdir tools && cd tools && npm init -y && npm install mermaid@10.9.1 puppeteer-core@22
node ../documentation/diagrams/render_png.mjs <path of tools> balancing_status.mmd balancing_status.png
```

The script uses the local Chrome (`C:/Program Files/Google/Chrome/Application/chrome.exe`, or the
path given as fourth argument), the Mermaid `base` theme, white label backgrounds and 2x scale.
