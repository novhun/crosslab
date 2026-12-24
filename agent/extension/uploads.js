// Notes the name and size of files that are picked, dropped or pasted into a personal cloud or chat site.
// It cannot see whether the person then cancels, so the log means "was given to this site".
const report = (list) => {
  const files = [...(list || [])].map((f) => ({ name: f.name, size: f.size }));
  if (files.length) chrome.runtime.sendMessage({ files });
};
addEventListener("change", (e) => e.target instanceof HTMLInputElement && e.target.type === "file" && report(e.target.files), true);
addEventListener("drop", (e) => report(e.dataTransfer?.files), true);
addEventListener("paste", (e) => report(e.clipboardData?.files), true);
