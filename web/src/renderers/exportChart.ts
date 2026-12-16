/** SVG remains the rendering source; canvas is used only for bounded PNG export. */
export interface ExportableChart {
  renderToSVGString(): string;
  getWidth(): number;
  getHeight(): number;
}
export const MAX_EXPORT_SIDE = 4096;
export const MAX_EXPORT_PIXELS = 8_388_608;
export function exportDimensions(width: number, height: number) {
  if (![width, height].every(v => Number.isFinite(v) && v > 0)) throw new Error('invalid_export_size');
  const scale = Math.min(2, MAX_EXPORT_SIDE / width, MAX_EXPORT_SIDE / height,
    Math.sqrt(MAX_EXPORT_PIXELS / width / height));
  return { width: Math.max(1, Math.floor(width * scale)), height: Math.max(1, Math.floor(height * scale)) };
}
function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob), link = document.createElement('a');
  try {
    link.href = url; link.download = filename; document.body.append(link); link.click();
  } finally {
    link.remove();
    // Give the browser download manager enough time to consume the blob URL before revocation.
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
function svgBlob(instance: ExportableChart): Blob {
  return new Blob([instance.renderToSVGString()], { type: 'image/svg+xml;charset=utf-8' });
}
export function exportSvg(instance: ExportableChart, filename: string): Blob {
  const blob = svgBlob(instance);
  download(blob, filename.replace(/\.(svg|png)$/i, '') + '.svg');
  return blob;
}
export async function exportPng(instance: ExportableChart, filename: string): Promise<Blob> {
  const size = exportDimensions(instance.getWidth(), instance.getHeight());
  // Use a data URL so SVG rasterization complies with the strict img-src 'self' data: CSP.
  const src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(instance.renderToSVGString());
  const image = new Image();
  const canvas = document.createElement('canvas');
  try {
    await new Promise<void>((resolve, reject) => {
      image.onload = () => resolve(); image.onerror = () => reject(new Error('svg_decode_failed')); image.src = src;
    });
    canvas.width = size.width; canvas.height = size.height;
    const context = canvas.getContext('2d');
    if (!context) throw new Error('canvas_unavailable');
    context.drawImage(image, 0, 0, size.width, size.height);
    const blob = await new Promise<Blob>((resolve, reject) => {
      canvas.toBlob(value => value && value.type === 'image/png' ? resolve(value) : reject(new Error('png_encode_failed')), 'image/png');
    });
    download(blob, filename.replace(/\.(svg|png)$/i, '') + '.png');
    return blob;
  } finally {
    image.onload = null; image.onerror = null;
    canvas.width = 0; canvas.height = 0;
  }
}
