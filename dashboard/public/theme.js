// Runs before the page is drawn, so a chosen theme never flashes the other one first.
try {
  const theme = localStorage.getItem("reeve:theme");
  if (theme === "light" || theme === "dark")
    document.documentElement.dataset.theme = theme;
} catch {
  // Without storage the page follows the device.
}
