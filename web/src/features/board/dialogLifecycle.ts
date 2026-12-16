/** Native modal focus handling leaves Tab traversal to the browser. */
export function openFocusDialog(node: HTMLDialogElement, afterLayout: () => void) {
  const previous = document.activeElement;
  node.showModal();
  const frame = requestAnimationFrame(afterLayout);
  return () => {
    cancelAnimationFrame(frame);
    if (node.open) node.close();
    if (previous instanceof HTMLElement && previous.isConnected) previous.focus();
  };
}
export function cancelFocusDialog(event: { preventDefault(): void }, close: () => void) {
  event.preventDefault(); close();
}
