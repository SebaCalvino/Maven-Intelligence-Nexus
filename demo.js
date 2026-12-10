const demo = document.querySelector("#demo");
const steps = [...document.querySelectorAll("#steps li")];
const windows = [...document.querySelectorAll(".mock-window")];
const message = document.querySelector("#message");
const fullscreen = document.querySelector("#fullscreen");
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
let timers = [];

function reset() {
  timers.forEach(clearTimeout);
  timers = [];
  steps.forEach(step => step.removeAttribute("aria-current"));
  windows.forEach(window => window.classList.remove("revealed"));
}

function showStep(index, text) {
  steps.forEach(step => step.removeAttribute("aria-current"));
  steps[index].setAttribute("aria-current", "step");
  message.textContent = text;
}

function showDesktop(text) {
  reset();
  demo.removeAttribute("data-running");
  showStep(3, text);
}

function later(action, delay) {
  timers.push(setTimeout(action, delay));
}

document.querySelector("#start").addEventListener("click", () => {
  reset();
  demo.setAttribute("data-running", "");
  const timing = reducedMotion.matches ? 0.5 : 1;
  showStep(0, "Desbloqueo simulado");
  later(() => showStep(1, "Primer aplauso"), 800 * timing);
  later(() => showStep(1, "Segundo aplauso"), 1160 * timing);
  later(() => showStep(2, "«Maven, estoy de vuelta»"), 1720 * timing);
  later(() => showStep(3, "Frase confirmada. Abriendo el escritorio…"), 2700 * timing);
  windows.forEach((window, index) => {
    later(() => window.classList.add("revealed"), (2880 + index * 120) * timing);
  });
  later(() => showDesktop("Escritorio de muestra"), 3800 * timing);
});

document.querySelector("#desktop").addEventListener("click", () => {
  showDesktop("Escritorio de muestra");
});

if (document.fullscreenEnabled && demo.requestFullscreen) {
  fullscreen.hidden = false;
  fullscreen.addEventListener("click", async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await demo.requestFullscreen();
    } catch {
      message.textContent = "Pantalla completa no disponible en este navegador.";
    }
  });
  document.addEventListener("fullscreenchange", () => {
    fullscreen.textContent = document.fullscreenElement ? "Salir de pantalla completa" : "Pantalla completa";
  });
}

showDesktop("Escritorio de muestra");
