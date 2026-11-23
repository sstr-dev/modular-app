/**
 * Prepares photos in the browser before upload: honours the EXIF
 * orientation, downsizes, re-encodes (which drops EXIF data such as GPS
 * positions) and renders a thumbnail. The server has no image library.
 */

const MAX_EDGE = 2560
const THUMB_EDGE = 400
const QUALITY = 0.85

export type PreparedImage = {
  image: File
  thumbnail: Blob
  width: number
  height: number
}

function encode(bitmap: ImageBitmap, edge: number, type: string) {
  const scale = Math.min(1, edge / Math.max(bitmap.width, bitmap.height))
  const width = Math.max(1, Math.round(bitmap.width * scale))
  const height = Math.max(1, Math.round(bitmap.height * scale))
  const canvas = document.createElement("canvas")
  canvas.width = width
  canvas.height = height
  const context = canvas.getContext("2d")
  if (!context) throw new Error("Images cannot be processed in this browser")
  context.drawImage(bitmap, 0, 0, width, height)
  return new Promise<{ blob: Blob; width: number; height: number }>(
    (resolve, reject) =>
      canvas.toBlob(
        (blob) =>
          blob
            ? resolve({ blob, width, height })
            : reject(new Error("Could not encode the image")),
        type,
        QUALITY,
      ),
  )
}

/**
 * Throws a readable error for files the browser cannot decode (e.g. HEIC).
 * `maxEdge` limits the main image (logos use a small one).
 */
export async function prepareImage(
  file: File,
  maxEdge = MAX_EDGE,
): Promise<PreparedImage> {
  let bitmap: ImageBitmap
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: "from-image" })
  } catch {
    throw new Error(`${file.name}: this image format cannot be read here`)
  }
  try {
    // WebP keeps photos small; browsers without WebP encoding return PNG.
    const full = await encode(bitmap, maxEdge, "image/webp")
    const thumb = await encode(bitmap, THUMB_EDGE, "image/webp")
    const extension = full.blob.type === "image/webp" ? "webp" : "png"
    const base = file.name.replace(/\.[^.]*$/, "") || "image"
    return {
      image: new File([full.blob], `${base}.${extension}`, {
        type: full.blob.type,
      }),
      thumbnail: thumb.blob,
      width: full.width,
      height: full.height,
    }
  } finally {
    bitmap.close()
  }
}
