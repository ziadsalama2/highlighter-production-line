const stateBadge = document.getElementById("state-badge");
const machineState = document.getElementById("machine-state");
const totalProduced = document.getElementById("total-produced");
const acceptedCount = document.getElementById("accepted-count");
const defectiveCount = document.getElementById("defective-count");
const currentStation = document.getElementById("current-station");
const temperature = document.getElementById("temperature");
const messagePanel = document.getElementById("message-panel");
const messageHeading = document.getElementById("message-heading");
const latestMessage = document.getElementById("latest-message");
const controlMessage = document.getElementById("control-message");

async function updateStatus() {
  try {
    const response = await fetch("/api/status");
    if (!response.ok) {
      throw new Error("Status request failed.");
    }

    const status = await response.json();
    machineState.textContent = status.state;
    stateBadge.className = `state-badge ${status.state.toLowerCase()}`;
    totalProduced.textContent = status.total_produced;
    acceptedCount.textContent = status.accepted_highlighters;
    defectiveCount.textContent = status.defective_highlighters;
    currentStation.textContent = status.current_station;
    temperature.textContent = Number(status.temperature_c).toFixed(1);
    latestMessage.textContent = status.latest_message;

    messagePanel.className = `panel message-panel message-${status.latest_message_type}`;
    messageHeading.textContent =
      status.latest_message_type === "fault"
        ? "MACHINE FAULT"
        : status.latest_message_type === "defect"
          ? "LATEST PRODUCT DEFECT"
          : "LATEST EVENT";
  } catch (error) {
    controlMessage.textContent = "Cannot reach the HMI server.";
  }
}

async function sendCommand(path, body) {
  controlMessage.textContent = "";
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    const result = await response.json();
    if (!response.ok) {
      throw new Error(result.error || "The command could not be completed.");
    }
    controlMessage.textContent = "Command completed.";
    await updateStatus();
  } catch (error) {
    controlMessage.textContent = error.message;
  }
}

document.getElementById("start-button").addEventListener("click", () => {
  sendCommand("/api/start");
});

document.getElementById("stop-button").addEventListener("click", () => {
  sendCommand("/api/stop");
});

document.getElementById("reset-button").addEventListener("click", () => {
  sendCommand("/api/reset");
});

document.getElementById("temperature-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const temperatureC = Number(document.getElementById("temperature-input").value);
  sendCommand("/api/temperature", { temperature_c: temperatureC });
});

updateStatus();
window.setInterval(updateStatus, 1000);
