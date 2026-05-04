FROM python:3.11-slim

WORKDIR /app

# System deps required by Camoufox/Firefox headless
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl wget ca-certificates gnupg \
    # GTK3 + GLib (Firefox XPCOM requirement)
    libgtk-3-0 libglib2.0-0 \
    # X11 / display stack for headless
    libx11-6 libx11-xcb1 libxcb1 libxcomposite1 libxcursor1 \
    libxdamage1 libxext6 libxfixes3 libxi6 libxrandr2 libxrender1 \
    libxss1 libxtst6 \
    # Fonts (prevents font-loading crashes)
    fonts-liberation fontconfig \
    # NSS / crypto
    libnss3 libnspr4 \
    # Audio stub (Firefox links against it even in headless)
    libasound2 \
    # Mesa software GL -- required for WebGL in headless containers.
    # Without this Akamai's sensor script (ak_bmsc) fails to run and
    # never issues cookies, causing 403 on CorpServices.asmx POSTs.
    # Package names in Debian trixie: libgl1-mesa-glx->libgl1, libegl1-mesa->libegl1
    libgl1-mesa-dri libgl1 libegl1 \
    # Misc
    libdbus-glib-1-2 libpci3 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN python -m camoufox fetch

COPY src/ ./src/

RUN mkdir -p /app/data /app/sessions

CMD ["sh", "-c", "find /app/sessions -name 'SingletonLock' -delete 2>/dev/null || true && python -u -m src.main"]
