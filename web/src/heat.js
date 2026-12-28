// where things spent their time, from the bottom middle of each box (the feet, for a person)
export const SIZE = 64
const FAINT = 0.18  // below this a place was only passed through; colouring it hides where the time went

/** A SIZE by SIZE grid from 0 to 1. The square root keeps brief visits visible beside long stays. */
export function density(things) {
  const counts = new Float32Array(SIZE * SIZE)
  const cell = (v) => Math.min(Math.max(Math.floor(v * SIZE), 0), SIZE - 1)
  for (const thing of things) {
    for (const track of thing.tracks) {
      for (const [, x, y, w, h] of track) counts[cell(y + h) * SIZE + cell(x + w / 2)] += 1
    }
  }
  const most = counts.reduce((a, b) => Math.max(a, b), 0)
  return counts.map((v) => (most ? Math.sqrt(v / most) : 0))
}

/** The grid as a small see-through picture, to be stretched over the video. */
export function heatPicture(things) {
  const small = Object.assign(document.createElement('canvas'), { width: SIZE, height: SIZE })
  const pen = small.getContext('2d')
  const picture = pen.createImageData(SIZE, SIZE)
  density(things).forEach((v, i) => {
    const hot = Math.max((v - FAINT) / (1 - FAINT), 0)  // red, then orange, then yellow
    picture.data.set([255, 255 * Math.min(hot * 1.3, 1), 0, hot && 110 + 140 * Math.min(hot * 1.5, 1)], i * 4)
  })
  pen.putImageData(picture, 0, 0)
  const soft = Object.assign(document.createElement('canvas'), { width: SIZE * 4, height: SIZE * 4 })
  const out = soft.getContext('2d')
  out.filter = 'blur(3px)'
  out.drawImage(small, 0, 0, soft.width, soft.height)
  return soft
}
