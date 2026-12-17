import { createRequire } from 'module';
import { readFileSync } from 'fs';
// Render a Mermaid state diagram (.mmd) to a PNG with headless Chrome.
// Usage: node render_png.mjs <node_modules dir with mermaid@10.9.1 and puppeteer-core> <in.mmd> <out.png> [chrome.exe]
const [modDir, srcPath, outPng, chrome] = process.argv.slice(2);
const require = createRequire(modDir + '/package.json');
const puppeteer = require('puppeteer-core');
const lib = readFileSync(modDir + '/node_modules/mermaid/dist/mermaid.min.js', 'utf8');
const src = readFileSync(srcPath, 'utf8');
const b = await puppeteer.launch({ executablePath: chrome || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: 'new' });
const p = await b.newPage();
await p.setViewport({ width: 1600, height: 1000, deviceScaleFactor: 2 });
await p.setContent('<!DOCTYPE html><html><body style="margin:0;background:#fff"><style>#d .edgeLabel rect{fill:#fff!important;opacity:1!important}#d span.edgeLabel,#d .edgeLabel div{background:#fff!important}</style><div id="d" style="display:inline-block;padding:24px;background:#fff"></div></body></html>');
await p.addScriptTag({ content: lib });
await p.evaluate(async (src) => {
  mermaid.initialize({ startOnLoad: false, theme: 'base', securityLevel: 'strict', htmlLabels: false,
    state: { htmlLabels: false, padding: 14, nodeSpacing: 60, rankSpacing: 90 },
    themeVariables: { fontFamily: 'Arial, Helvetica, sans-serif', fontSize: '16px',
      primaryColor: '#ffffff', primaryBorderColor: '#5b6469', primaryTextColor: '#111416',
      lineColor: '#5b6469', textColor: '#111416', edgeLabelBackground: '#ffffff', labelBackgroundColor: '#ffffff' } });
  const r = await mermaid.render('balancing', src);
  const d = document.getElementById('d');
  d.innerHTML = r.svg;
  const svg = d.querySelector('svg');
  const vb = svg.viewBox.baseVal;
  svg.style.maxWidth = 'none';
  svg.setAttribute('width', vb.width);
  svg.setAttribute('height', vb.height);
}, src);
const el = await p.$('#d');
await el.screenshot({ path: outPng });
await b.close();
console.log('ok');
