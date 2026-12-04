// MessMind Arduino Uno + HX711 serial reader
// Expected Arduino output: MM_WEIGHT:123.45\n at 9600 baud.
const connectButton = document.getElementById("connectArduino");
const weightDisplay = document.getElementById("weightValue");
const statusDisplay = document.getElementById("connectionStatus");
let serialPort;
let serialReader;
let serialReading = false;
if (connectButton) connectButton.addEventListener("click", connectArduino);
async function connectArduino() {
  try {
    if (!('serial' in navigator)) { alert('Web Serial is supported in desktop Google Chrome or Edge.'); return; }
    if (serialReading) { statusDisplay.textContent='Arduino is already connected'; return; }
    serialPort = await navigator.serial.requestPort();
    await serialPort.open({ baudRate: 9600 });
    statusDisplay.textContent = 'Arduino connected · waiting for HX711…';
    serialReading = true;
    const decoder = new TextDecoder();
    let buffer = '';
    serialReader = serialPort.readable.getReader();
    while (true) {
      const {value, done} = await serialReader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream:true});
      const lines = buffer.split(/\r?\n/); buffer = lines.pop();
      for (const line of lines) {
        const match = line.trim().match(/^MM_WEIGHT:(-?\d+(?:\.\d+)?)$/);
        if (!match) continue;
        const weight = Number(match[1]);
        if (!Number.isFinite(weight)) continue;
        if (weightDisplay) weightDisplay.textContent = weight.toFixed(2) + ' g';
        // Fill the active capture form with the current live HX711 reading.
        const activeSection = document.querySelector('.section.active');
        const target = activeSection && activeSection.id === 'capture' ? document.getElementById('wasteInput2') : document.getElementById('wasteInput');
        if (target) {
          target.value = Math.max(0, weight).toFixed(2);
          target.dispatchEvent(new CustomEvent('messmind:weight', { detail: { weight } }));
        }
        if (statusDisplay) statusDisplay.textContent = 'Arduino connected · live HX711 reading';
      }
    }
  } catch (error) {
    console.error(error);
    if (statusDisplay) statusDisplay.textContent = 'Connection failed · check USB/9600 baud';
  } finally { serialReading = false; }
}
