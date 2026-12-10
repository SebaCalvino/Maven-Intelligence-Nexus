(() => {
    async function runRequestedAction() {
        const options = globalThis.mavenDeskDot;
        const request = /^#maven-(call)=(\d{10})\.([a-f0-9]{32})\.([a-f0-9]{64})$/.exec(location.hash);
        if (!options || !request) return;

        const [, action, seconds, nonce, signature] = request;
        const isCall = action === "call";
        const target = isCall ? options.url : options.playlist;
        const currentPage = () => location.origin + location.pathname;
        if (!target || currentPage() !== target) return;

        const cacheKey = "maven-" + action;
        const age = Date.now() / 1000 - Number(seconds);
        if (age < -2 || age > 45 || sessionStorage.getItem(cacheKey) === nonce) return;

        const bytes = (hex) => Uint8Array.from(hex.match(/.{2}/g), (pair) => Number.parseInt(pair, 16));
        const key = await crypto.subtle.importKey(
            "raw", bytes(options.key), {name: "HMAC", hash: "SHA-256"}, false, ["verify"]
        );
        const message = new TextEncoder().encode([action, target, seconds, nonce].join("|"));
        if (!await crypto.subtle.verify("HMAC", key, bytes(signature), message) ||
            currentPage() !== target) return;

        sessionStorage.setItem(cacheKey, nonce);
        history.replaceState(history.state, "", location.pathname + location.search);
        const names = ["iniciar llamada", "start call"];
        const selector = isCall ? "button, [role='button'], [role='checkbox'], input[type='checkbox']" : "button";
        let clicked = false;
        const originalTitle = document.title;
        function report(stage) {
            if (isCall) document.title = "Maven-" + nonce + "-" + stage;
        }
        if (isCall) {
            report("chat");
            setTimeout(() => {
                if (document.title.startsWith("Maven-" + nonce + "-")) document.title = originalTitle;
            }, 26000);
        }
        const deadline = performance.now() + 20000;
        while (performance.now() < deadline && currentPage() === target) {
            if (!isCall || document.visibilityState === "visible") {
                if (isCall) {
                    const active = [...document.querySelectorAll("button,[role='button']")].some(el =>
                        el.getClientRects().length && getComputedStyle(el).visibility === "visible" &&
                        ["end call","hang up","finalizar llamada","terminar llamada","colgar"].includes(
                            (el.getAttribute("aria-label") || el.title || el.textContent || "").trim().toLowerCase()));
                    if (active) { report("active"); return; }
                    report(clicked ? "clicked" : "chat");
                }
                const buttons = [...document.querySelectorAll(selector)].filter((element) => {
                    const label = element.getAttribute("aria-label") || element.getAttribute("title") ||
                        element.textContent || "";
                    return names.includes(label.trim().toLowerCase()) && !element.disabled && !element.checked &&
                        element.getAttribute("aria-disabled") !== "true" &&
                        element.getAttribute("aria-checked") !== "true" && element.getClientRects().length > 0 &&
                        getComputedStyle(element).visibility === "visible";
                });
                if (!clicked && buttons.length === 1) {
                    clicked = true;
                    buttons[0].click();
                    if (!isCall) return;
                    report("clicked");
                }
            }
            await new Promise((resolve) => setTimeout(resolve, 250));
        }
    }

    runRequestedAction().catch(() => console.warn("Maven Intelligence Nexus: no se pudo solicitar el inicio."));
})();
