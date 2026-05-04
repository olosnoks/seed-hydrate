// Anti-detection: patch every JS property headless exposes differently
// from a real browser. These run before any page script via add_init_script.

// 1. The single most important flag
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });

// 2. Permissions API
const _origQuery = window.navigator.permissions?.query?.bind(navigator.permissions);
if (_origQuery) {
  window.navigator.permissions.query = (params) =>
    params.name === 'notifications'
      ? Promise.resolve({ state: 'default' })
      : _origQuery(params);
}

// 3. window.chrome
if (!window.chrome) {
  window.chrome = {
    app: { isInstalled: false, InstallState: {}, RunningState: {} },
    runtime: {},
    loadTimes: function() { return {}; },
    csi: function() { return {}; },
  };
}

// 4. Plugins and mimeTypes
(function() {
  const ua = navigator.userAgent || '';
  const isFirefox = /Firefox\//.test(ua);
  const isSafari  = /Safari\//.test(ua) && !/Chrome\//.test(ua);

  let pluginList, mimeList;

  if (isFirefox || isSafari) {
    pluginList = [];
    mimeList   = [];
  } else {
    const makeMime = (type, suffixes, desc, plugin) => ({
      type, suffixes, description: desc, enabledPlugin: plugin,
    });
    const makePlug = (name, filename, desc, mimes) => {
      const p = { name, filename, description: desc, length: mimes.length };
      mimes.forEach((m, i) => { p[i] = m; m.enabledPlugin = p; });
      p.item       = (i) => p[i] ?? null;
      p.namedItem  = (n) => mimes.find(m => m.type === n) ?? null;
      return p;
    };

    const pdfMime  = makeMime('application/pdf', 'pdf', 'Portable Document Format', null);
    const pdfMime2 = makeMime('text/pdf', 'pdf', 'Portable Document Format', null);
    const pdfPlugin  = makePlug('PDF Viewer', 'internal-pdf-viewer', 'Portable Document Format', [pdfMime, pdfMime2]);
    const pdfPlugin2 = makePlug('Chrome PDF Viewer', 'internal-pdf-viewer', 'Portable Document Format', [pdfMime, pdfMime2]);
    const pdfPlugin3 = makePlug('Chromium PDF Viewer', 'internal-pdf-viewer', 'Portable Document Format', [pdfMime, pdfMime2]);

    pluginList = [pdfPlugin, pdfPlugin2, pdfPlugin3];
    mimeList   = [pdfMime, pdfMime2];
  }

  const makePluginArray = (list) => Object.assign([], list, {
    length: list.length,
    item:      (i) => list[i] ?? null,
    namedItem: (n) => list.find(p => p.name === n) ?? null,
    refresh:   () => {},
  });

  const makeMimeArray = (list) => Object.assign([], list, {
    length: list.length,
    item:      (i) => list[i] ?? null,
    namedItem: (t) => list.find(m => m.type === t) ?? null,
  });

  Object.defineProperty(navigator, 'plugins',   { get: () => makePluginArray(pluginList), configurable: true });
  Object.defineProperty(navigator, 'mimeTypes', { get: () => makeMimeArray(mimeList),     configurable: true });
})();

// 5. Languages
Object.defineProperty(navigator, 'language',  { get: () => 'en-US' });
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });

// 6. screen depth
Object.defineProperty(screen, 'colorDepth', { get: () => 24 });
Object.defineProperty(screen, 'pixelDepth',  { get: () => 24 });

// 7. WebGL vendor/renderer — masks SwiftShader / headless signal
try {
  const getParam = WebGLRenderingContext.prototype.getParameter;
  WebGLRenderingContext.prototype.getParameter = function(param) {
    if (param === 37445) return 'Intel Inc.';
    if (param === 37446) return 'Intel Iris OpenGL Engine';
    return getParam.call(this, param);
  };
} catch (_) {}
