/** Paire synthétique au résultat connu : 9 cellules de 30 pixels, dont 4 fluorescentes (44,4 %). */
const SIZE = 256;
const CENTERS = [50, 128, 206].flatMap((y) => [50, 128, 206].map((x) => ({ x, y })));
export const POSITIVES = 4;

function tiff16(pixels: Uint16Array): Buffer {
  const entries: [tag: number, type: number, value: number][] = [
    [256, 4, SIZE],
    [257, 4, SIZE],
    [258, 3, 16],
    [259, 3, 1],
    [262, 3, 1],
    [273, 4, 8],
    [277, 3, 1],
    [278, 4, SIZE],
    [279, 4, pixels.byteLength],
  ];
  const header = Buffer.alloc(8);
  header.write("II", 0, "ascii");
  header.writeUInt16LE(42, 2);
  header.writeUInt32LE(8 + pixels.byteLength, 4);
  const directory = Buffer.alloc(2 + entries.length * 12 + 4);
  directory.writeUInt16LE(entries.length, 0);
  entries.forEach(([tag, type, value], i) => {
    const at = 2 + i * 12;
    directory.writeUInt16LE(tag, at);
    directory.writeUInt16LE(type, at + 2);
    directory.writeUInt32LE(1, at + 4);
    directory.writeUInt32LE(value, at + 8);
  });
  return Buffer.concat([header, Buffer.from(pixels.buffer), directory]);
}

function paint(background: number, noise: number, cell: (index: number) => number): Buffer {
  let seed = 1;
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647; // reproductible
  const pixels = new Uint16Array(SIZE * SIZE);
  for (let y = 0; y < SIZE; y++) {
    for (let x = 0; x < SIZE; x++) {
      let value = background + (random() + random() - 1) * noise;
      CENTERS.forEach((c, i) => {
        const edge = 1 / (1 + Math.exp(Math.hypot(x - c.x, y - c.y) - 15)); // bord adouci
        value += (cell(i) - background) * edge;
      });
      pixels[y * SIZE + x] = Math.round(value);
    }
  }
  return tiff16(pixels);
}

export const syntheticPair = (name: string) => [
  { name: `${name}_gris.tif`, mimeType: "image/tiff", buffer: paint(1000, 60, () => 2500) },
  { name: `${name}_fluo.tif`, mimeType: "image/tiff", buffer: paint(200, 16, (i) => (i < POSITIVES ? 2000 : 240)) },
];
export const CELL = { positive: CENTERS[0]!, negative: CENTERS[8]! };
