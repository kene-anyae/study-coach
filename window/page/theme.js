// The themes. Each one is two colors and a picture, and everything else is calculated from them:
// first the palette with colors that can be read, then the picture behind the page.

export const THEMES = {
  "late-night": { title: "Late night", background: "#12141f", accent: "#6f86ff", picture: "city" },
  ember: { title: "Ember", background: "#1b1113", accent: "#ff5a4f", picture: "peaks" },
  "pure-black": { title: "Pure black", background: "#000000", accent: "#f4f4f4", picture: "eclipse" },
  daylight: { title: "Daylight", background: "#ffffff", accent: "#1f5eff", picture: "clouds" },
  sakura: { title: "Sakura", background: "#ffeef2", accent: "#c92a5f", picture: "petals" },
  "deep-sea": { title: "Deep sea", background: "#06222b", accent: "#35d0ba", picture: "depths" },
};

const WHITE = "#ffffff";
const BLACK = "#000000";

/* ---------- Colors: always like "#1f5eff", or "#1f5eff80" with transparency ---------- */

// How much light each of the 256 steps of a color channel gives. The formula is the sRGB standard.
const LIGHT_OF_STEP = Array.from({ length: 256 }, (_, step) => {
  const value = step / 255;
  return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
});

/** "#ff8000" becomes [255, 128, 0]. */
function channels(color) {
  const number = parseInt(color.slice(1, 7), 16);
  return [number >> 16, (number >> 8) & 255, number & 255];
}

function twoDigits(value) {
  return Math.round(value).toString(16).padStart(2, "0");
}

/** How bright a color looks, from 0 to 1. */
function luminance(color) {
  const [red, green, blue] = channels(color);
  return 0.2126 * LIGHT_OF_STEP[red] + 0.7152 * LIGHT_OF_STEP[green] + 0.0722 * LIGHT_OF_STEP[blue];
}

/** From 1 (the same brightness) to 21 (black on white). Text needs at least 4.5. */
function contrast(first, second) {
  const one = luminance(first);
  const two = luminance(second);
  return (Math.max(one, two) + 0.05) / (Math.min(one, two) + 0.05);
}

/** A share of 0 gives `from`, a share of 1 gives `to`. */
function mix(from, to, share) {
  const target = channels(to);
  const mixed = channels(from).map((value, i) => value + (target[i] - value) * share);
  return "#" + mixed.map(twoDigits).join("");
}

/** A share of 0 cannot be seen, a share of 1 is solid. */
function translucent(color, share) {
  return color + twoDigits(share * 255);
}

/** The color you see when a translucent color lies on another one. */
function layOver(top, behind) {
  return mix(behind, top.slice(0, 7), parseInt(top.slice(7), 16) / 255);
}

function canBeRead(text, backgrounds) {
  return backgrounds.every((background) => contrast(text, background) >= 4.5);
}

/** White or black, whichever can be read better. Not quite black if that is enough. */
function textOn(color) {
  if (contrast(WHITE, color) >= contrast(BLACK, color)) return WHITE;
  return contrast("#111111", color) >= 7 ? "#111111" : BLACK;
}

/** Try one percentage after the other, and return the first color that is good. */
function firstGood(from, to, step, makeColor, isGood, otherwise) {
  for (let percent = from; step < 0 ? percent >= to : percent <= to; percent += step) {
    const color = makeColor(percent / 100);
    if (isGood(color)) return color;
  }
  return otherwise;
}

/** The darkest and the brightest color of a list. What can be read on both can be read on all. */
function extremes(colors) {
  const sorted = [...colors].sort((one, two) => luminance(one) - luminance(two));
  return [sorted[0], sorted.at(-1)];
}

/** The 15 tones of the picture, from its darkest to its brightest point. */
function tonesOf(background, near, far, isDark) {
  const [first, middle, last, middleAt] = isDark
    ? [near, background, far, 0.24]
    : [far, mix(background, far, 0.32), near, 0.62];
  return Array.from({ length: 15 }, (_, i) => {
    const place = i / 14;
    return place < middleAt
      ? mix(first, middle, place / middleAt)
      : mix(middle, last, (place - middleAt) / (1 - middleAt));
  });
}

/** Calculate all colors of a theme. Every text can be read on everything that can be behind it. */
function makePalette(background, accent) {
  const ink = textOn(background);
  const isDark = ink === WHITE;
  const opposite = isDark ? BLACK : WHITE;

  // The two ends of the picture. `far` gets as much of the accent as the text on it allows.
  const near = mix(background, opposite, isDark ? 0.55 : 0.9);
  const far = firstGood(
    isDark ? 62 : 40, 2, -2,
    (share) => mix(background, accent, share),
    (color) => extremes(tonesOf(background, near, color, isDark))
      .every((tone) => contrast(ink, tone) >= 7.5),
    background,
  );
  const tones = tonesOf(background, near, far, isDark);

  // A card is glass: the picture shines through. So a text on it can have all these behind it.
  const glass = translucent(background, 0.55);
  const onCard = [background, ...tones.map((tone) => layOver(glass, tone))];

  // Something raised lies on a card, and something chosen lies on that.
  const stack = (raisedColor, chosenColor) => {
    const raisedOnCard = onCard.map((color) => layOver(raisedColor, color));
    const chosenOnRaised = raisedOnCard.map((color) => layOver(chosenColor, color));
    return { raised: extremes(raisedOnCard), chosen: extremes(chosenOnRaised) };
  };
  let raised = translucent(ink, isDark ? 0.09 : 0.06);
  let chosen = isDark ? translucent(ink, 0.16) : translucent(WHITE, 0.8);
  let layers = stack(raised, chosen);
  if (!canBeRead(ink, [...layers.raised, ...layers.chosen])) {
    raised = translucent(opposite, 0.09);
    chosen = translucent(opposite, 0.16);
    layers = stack(raised, chosen);
  }

  const behindText = [...extremes(onCard), ...layers.raised];
  const soft = firstGood(
    36, 4, -4,
    (share) => mix(ink, background, share),
    (color) => canBeRead(color, [background, ...extremes(tones), ...behindText]),
    ink,
  );
  const link = firstGood(
    0, 95, 5,
    (share) => mix(accent, ink, share),
    (color) => canBeRead(color, behindText),
    ink,
  );

  // A dialog and the navigation lie over the page, so anything from white to black can be behind.
  const glassOver = firstGood(
    60, 98, 2,
    (share) => translucent(background, share),
    (color) => [WHITE, BLACK].every((behind) => {
      const plain = layOver(color, behind);
      const raisedOnIt = layOver(raised, plain);
      return canBeRead(soft, [plain, raisedOnIt])
        && canBeRead(link, [plain, raisedOnIt])
        && canBeRead(ink, [plain, raisedOnIt, layOver(chosen, raisedOnIt)]);
    }),
    translucent(background, 1),
  );

  // A button goes from a darker accent to a brighter one, and its text can be read on both.
  const onAccent = textOn(accent);
  const isGood = (color) => canBeRead(onAccent, [color]);
  const accentLow = firstGood(36, 2, -2, (share) => mix(accent, BLACK, share), isGood, accent);
  const accentHigh = firstGood(30, 2, -2, (share) => mix(accent, WHITE, share), isGood, accent);

  return {
    isDark, ink, soft, link, glass, glassOver, raised, accentLow, accentHigh, onAccent, tones,
  };
}

/* ---------- Small helpers for the pictures ---------- */

function clamp(value) {
  return Math.min(1, Math.max(0, value));
}

/** 0 before `start`, 1 after `end`, and a soft curve between them. Also works backwards. */
function smooth(start, end, value) {
  const t = clamp((value - start) / (end - start));
  return t * t * (3 - 2 * t);
}

/** Like Math.random, but with the same numbers each time, so a picture never changes. */
function makeRandom(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// 256 x 256 random numbers from 0 to 1. Everything that looks natural comes from them.
const RANDOM_TABLE = Float32Array.from({ length: 65536 }, makeRandom(7));

function tableAt(column, row) {
  return RANDOM_TABLE[((row & 255) << 8) | (column & 255)];
}

/** Soft hills and valleys from 0 to 1: the random numbers, with smooth ways between them. */
function noise(x, y) {
  const column = Math.floor(x);
  const row = Math.floor(y);
  let right = x - column;
  let down = y - row;
  right = right * right * (3 - 2 * right);
  down = down * down * (3 - 2 * down);
  const a = tableAt(column, row);
  const b = tableAt(column + 1, row);
  const c = tableAt(column, row + 1);
  const d = tableAt(column + 1, row + 1);
  return a + (b - a) * right + (c - a + (a - b - c + d) * right) * down;
}

/** Noise with finer and finer noise on top, like clouds and rocks. */
function roughNoise(x, y, layers) {
  let sum = 0;
  let strength = 0.5;
  let total = 0;
  for (let i = 0; i < layers; i++) {
    sum += noise(x, y) * strength;
    total += strength;
    strength *= 0.5;
    x = x * 2.03 + 17.1;
    y = y * 2.03 + 9.7;
  }
  return sum / total;
}

/* ---------- The pictures ----------

Each function prepares a picture and returns another function, which says how light a point is,
from 0 to 1. That one gets:
  x            0 is below the moon or the sun. 1 is as far to the right as the page is high
  y            0 is the top of the page, 1 is the bottom
  size         of the moon or the sun: 1, and less on a narrow page
  column, row  the same point, counted in points of the picture                                  */

const PICTURES = {
  // Mountains with fog between them. The light is behind them.
  peaks() {
    const random = makeRandom(12);
    const mountains = [];
    // From near to far. In each row the low ones come first, because they stand in front.
    const rows = [
      { height: 0.97, vary: 0.1, step: 0.4, slope: 0.62, tone: 0.03, distance: 3 },
      { height: 0.8, vary: 0.13, step: 0.33, slope: 0.8, tone: 0.14, distance: 2 },
      { height: 0.62, vary: 0.16, step: 0.24, slope: 0.9, tone: 0.27, distance: 1 },
      { height: 0.43, vary: 0.19, step: 0.17, slope: 1.0, tone: 0.42, distance: 0 },
    ];
    for (const { height, vary, step, slope, tone, distance } of rows) {
      const row = [];
      for (let x = -3; x < 2; x += step * (0.6 + random() * 0.8)) {
        row.push({
          x,
          y: height + (random() - 0.35) * vary,
          leftSlope: slope * (0.75 + random() * 0.5),
          rightSlope: slope * (0.75 + random() * 0.5),
          tone,
          distance,
          shape: mountains.length * 3.7 + row.length * 7.3, // another place in the noise for each
        });
      }
      mountains.push(...row.sort((one, two) => two.y - one.y));
    }

    // Where each mountain begins in this column. 9 is far below the page.
    const outlineAt = (x) => mountains.map((mountain) => {
      const across = x - mountain.x;
      const away = Math.abs(across);
      if (away > 1.1) return 9;
      const slope = across < 0 ? mountain.leftSlope : mountain.rightSlope;
      const rocks = roughNoise(x * 11 + mountain.shape, mountain.distance * 5, 5) - 0.5;
      return mountain.y
        + away * slope * (1 - 0.18 * Math.min(1, away * 3))
        + rocks * 0.085 * Math.min(1, away * 22);
    });
    const outlines = new Map(); // the same column is needed for each row of the picture

    return (x, y) => {
      if (!outlines.has(x)) outlines.set(x, outlineAt(x));
      const outline = outlines.get(x);
      const cloud = roughNoise(x * 1.2 + 3, y * 6 + roughNoise(x * 2, y * 3, 2) * 1.1, 4);
      const fade = 1 - smooth(0.72, 1.05, y) * 0.75;

      const nearest = outline.findIndex((top) => y > top);
      if (nearest >= 0) {
        const mountain = mountains[nearest];
        const { distance, shape, tone } = mountain;
        const down = y - mountain.y;
        const across = x - mountain.x;
        // The edge between the light side and the dark side.
        const ridge = (roughNoise(down * 9 + mountain.x * 7, distance * 3, 4) - 0.5) * down * 1.5;
        const isLit = (across < ridge) === (mountain.x > 0);
        const tilt = across < 0 ? 9 : -9;
        const rocks = roughNoise(across * 16 + down * tilt + shape, down * 7, 4);
        const gully = smooth(0.46, 0.62, rocks);
        const light = (isLit ? 0.25 - gully * 0.17 : gully * 0.07 - 0.06)
          * (1 - distance * 0.2) * (0.45 + 0.75 * Math.exp(-Math.abs(x) * 1.5));
        const fog = smooth(0.04, 0.24, down) * (0.26 - distance * 0.055) * (0.5 + cloud * 0.95);
        return (tone + light * Math.exp(-down * 5) + fog) * fade;
      }

      const toSun = Math.hypot(x * 0.7, y - 0.34);
      const glow = 0.8 * Math.exp(-toSun * 2.7);
      return (0.13 + glow + (cloud - 0.5) * 0.9 * (0.25 + Math.exp(-toSun * toSun * 3))) * fade;
    };
  },

  // A city under a big moon.
  city() {
    const random = makeRandom(5);
    // Three rows of houses, from far to near. Each house is three numbers: its height, and what is
    // on its roof. The third is not used, but without it all other houses would change.
    const makeHouses = () => Array.from({ length: 256 }, () => [random(), random(), random()]);
    const rows = [
      { width: 0.045, houses: makeHouses(), ground: 0.66, height: 0.24, tone: 0.26 },
      { width: 0.07, houses: makeHouses(), ground: 0.78, height: 0.24, tone: 0.14 },
      { width: 0.11, houses: makeHouses(), ground: 0.93, height: 0.22, tone: 0.03 },
    ];
    const windowWidth = 0.0085;
    const windowHeight = 0.013;

    return (x, y, size) => {
      const toMoon = Math.hypot(x, y - 0.17) / size;
      const moon = smooth(0.172, 0.168, toMoon);
      const cloud = roughNoise(x * 1.7 + 8, y * 6.5, 5);
      let light = 0.12
        + 0.46 * Math.exp(-Math.max(0, toMoon - 0.17) * 3.4) * (1 - moon)
        + 0.24 * smooth(0.2, 0.75, y);
      light += moon * (0.98 + (roughNoise(x * 8 + 2, y * 8, 4) - 0.52) * 0.9);
      const veil = smooth(0.5, 0.74, cloud); // thin clouds, also in front of the moon
      light = light * (1 - veil * 0.62) + veil * (0.13 + 0.2 * Math.exp(-toMoon * 3));

      rows.forEach((row, i) => {
        const place = (x + 20) / row.width;
        const number = Math.floor(place);
        const across = place - number; // from 0 to 1 inside the house
        const [height, roof] = row.houses[number & 255];
        let top = row.ground - row.height * height ** 1.6;
        if (roof > 0.72 && Math.abs(across - 0.5) < 0.05) top -= 0.05; // an antenna
        if (roof < 0.25 && across > 0.25 && across < 0.75) top -= 0.025; // one more floor
        if (y <= top) return;

        light = row.tone + smooth(0, 0.35, y - top) * (0.14 - i * 0.04);
        const windowX = (x + 20) / windowWidth;
        const windowY = y / windowHeight;
        const windowColumn = Math.floor(windowX);
        const windowRow = Math.floor(windowY);
        const isLit = noise(windowColumn * 1.37 + i * 40, windowRow * 2.71)
          > 0.8 - 0.05 * i + 0.3 * smooth(0.55, 0.85, y);
        const isGlass = windowX - windowColumn < 0.62 && windowY - windowRow < 0.55;
        const isInside = across > 0.08 && across < 0.92 && y > top + 0.012;
        if (isLit && isGlass && isInside) light += 0.5 * (1 - 0.6 * smooth(0.6, 0.9, y));
      });
      return light * (1 - smooth(0.8, 1.1, y) * 0.6);
    };
  },

  // The sun behind the moon. Almost everything stays black.
  eclipse() {
    const random = makeRandom(9);
    const starKey = (column, row) => column * 4096 + row;
    const stars = new Map();
    for (let i = 0; i < 260; i++) {
      const key = starKey(Math.floor(random() * 1100), Math.floor(random() * 700));
      stars.set(key, 0.2 + 0.5 * random() ** 3);
    }
    const radius = 0.2;
    const beadAngle = -0.9; // where the last bit of the sun shines past the moon

    return (x, y, size, column, row) => {
      const down = y - 0.19;
      const angle = Math.atan2(down, x);
      const outside = Math.hypot(x, down) / size - radius;
      if (outside < 0) return 0.05 * smooth(-0.05, 0, outside);

      const rays = roughNoise(Math.cos(angle) * 2.2 + 9, Math.sin(angle) * 2.2 + 9, 4);
      const side = 0.65 + 0.35 * Math.cos(angle - beadAngle);
      const toBead = Math.hypot(
        x / size - radius * Math.cos(beadAngle),
        down / size - radius * Math.sin(beadAngle),
      );
      const star = stars.get(starKey(column, row)) ?? 0;
      return Math.exp(-outside * 55) * 1.1 * side
        + Math.exp(-outside * (5.5 + 9 * (1 - rays))) * 0.62 * (0.35 + rays)
        + Math.exp(-outside * 2.2) * 0.12
        + Math.exp(-toBead * 34) * 1.1
        + star * (1 - Math.exp(-outside * 4));
    };
  },

  // Above the clouds: heaps that the sun lights from its side.
  clouds() {
    return (x, y) => {
      const toSun = Math.hypot(x * 0.7, y - 0.16);
      let light = 0.3
        + 0.62 * Math.exp(-toSun * toSun * 3.4)
        + (roughNoise(x * 1.1 + 6, y * 7, 4) - 0.5) * 0.3;
      for (let i = 0; i < 5; i++) { // from far to near, each bank larger than the one behind it
        const fineness = 5.2 - i * 0.95;
        const hills = roughNoise(x * fineness * 0.55 + i * 23, i * 4.4, 2);
        const heaps = Math.abs(roughNoise(x * fineness * 2.2 + i * 7, i + 0.5, 4) * 2 - 1);
        const top = 0.4 + i * 0.135
          - (0.5 / fineness + 0.05) * hills * 2.1
          - (0.26 / fineness) * heaps * 1.6
          + 0.1;
        const depth = y - top;
        if (depth <= 0) continue;
        const inside = roughNoise(x * fineness * 1.5 + i * 9, y * fineness * 2 + 3, 5);
        light = 0.6
          + Math.exp(-depth * (13 - i)) * 0.34
          + (inside - 0.5) * 0.62 * smooth(0, 0.08, depth)
          - smooth(0.03, 0.26, depth) * 0.22
          + 0.14 * Math.exp(-toSun * 1.6);
      }
      return light;
    };
  },

  // Soft hills and falling petals.
  petals() {
    const random = makeRandom(21);
    const petals = Array.from({ length: 90 }, () => {
      const large = random();
      return {
        x: random() * 3.6 - 1.8,
        y: random(),
        angle: random() * 3.14,
        size: 0.006 + 0.017 * large ** 2.2,
        tone: 0.25 + 0.5 * random(),
      };
    });

    const isOnPetal = (petal, x, y) => {
      const across = x - petal.x;
      const down = y - petal.y;
      if (Math.abs(across) > petal.size || Math.abs(down) > petal.size) return false;
      const cos = Math.cos(petal.angle);
      const sin = Math.sin(petal.angle);
      const along = (across * cos + down * sin) / petal.size;
      const beside = (down * cos - across * sin) / (petal.size * 0.52);
      return Math.abs(along) < 1 && along * along + beside * beside * (1 + along * 0.6) < 1;
    };

    return (x, y, size) => {
      const toSun = Math.hypot(x, y - 0.17) / size;
      let light = 0.62
        + 0.3 * Math.exp(-toSun * 1.9)
        + (roughNoise(x * 1.2 + 2, y * 5, 4) - 0.5) * 0.28
        + smooth(0.16, 0.155, toSun) * 0.25;
      for (let i = 0; i < 4; i++) { // the hills, from far to near
        const top = 0.62 + i * 0.12
          - 0.13 * noise(x * (1.1 + i * 0.4) + i * 19, i * 3.1)
          - 0.035 * roughNoise(x * 9 + i * 7, i, 3);
        if (y > top) light = 0.66 - i * 0.12 + smooth(0, 0.22, y - top) * 0.24;
      }
      const petal = petals.findLast((one) => isOnPetal(one, x, y));
      return petal ? 0.12 + petal.tone * 0.4 : light;
    };
  },

  // Under water. Light falls in from above.
  depths() {
    const random = makeRandom(3);
    const dust = Array.from({ length: 120 }, () => ({
      x: random() * 3.2 - 1.6,
      y: random(),
      size: 0.0012 + random() ** 4 * 0.0035,
    }));

    return (x, y) => {
      const down = y + 0.42; // the light comes from a point above the page
      const angle = Math.atan2(x, down);
      const toLight = Math.hypot(x, down);
      const narrow = angle * angle;
      const ray = smooth(
        0.42, 0.78,
        roughNoise(angle * 9 + 20, 1.5, 3) * 0.75 + noise(angle * 31, 4) * 0.25,
      );
      let light = 0.12
        + 0.82 * Math.exp(-Math.max(0, toLight - 0.42) * 2.3) * Math.exp(-narrow * 1.1)
        + ray * 0.62 * Math.exp(-(toLight - 0.42) * 1.6) * Math.exp(-narrow * 1.6);
      const wave = Math.abs(noise(x * 5 + roughNoise(x * 4, y * 26, 2) * 2.4, y * 34) - 0.5);
      light += smooth(0.09, 0, wave) * 0.4 * Math.exp(-y * 13) * Math.exp(-narrow);
      for (let i = 0; i < 3; i++) { // the ground, from far to near
        const top = 0.8 + i * 0.09 - 0.2 * roughNoise(x * (1.3 + i * 0.5) + i * 13 + 3, i * 5, 5);
        if (y <= top) continue;
        light = 0.17 - i * 0.07
          + (roughNoise(x * 12, y * 12, 3) - 0.5) * 0.1
          + Math.exp(-(y - top) * 40) * 0.1 * Math.exp(-narrow);
      }
      for (const grain of dust) {
        if (Math.abs(x - grain.x) < grain.size && Math.abs(y - grain.y) < grain.size) light += 0.25;
      }
      return light;
    };
  },
};

/* ---------- Drawing ---------- */

// The picture has only 15 tones. This pattern, known as a Bayer matrix, decides which points of a
// square of 8 x 8 already get the next tone. From a distance, that looks like a smooth change.
const PATTERN = [
  0, 32, 8, 40, 2, 34, 10, 42,
  48, 16, 56, 24, 50, 18, 58, 26,
  12, 44, 4, 36, 14, 46, 6, 38,
  60, 28, 52, 20, 62, 30, 54, 22,
  3, 35, 11, 43, 1, 33, 9, 41,
  51, 19, 59, 27, 49, 17, 57, 25,
  15, 47, 7, 39, 13, 45, 5, 37,
  63, 31, 55, 23, 61, 29, 53, 21,
];
const POINT_SIZE = 2; // each point of the picture covers 2 x 2 pixels
const PIECE_MS = 10;

/** Let the browser do other work, such as a click. */
function pause() {
  return new Promise((resolve) => setTimeout(resolve));
}

/**
 * Draw a picture for a place with this width and height. `lightAt` is the moon's place, from 0
 * (left) to 1 (right). It is shown when it is complete, or never if `isOld()`.
 */
async function drawPicture(canvas, picture, palette, { width, height, lightAt }, isOld) {
  const columns = Math.ceil(width / POINT_SIZE);
  const rows = Math.ceil(height / POINT_SIZE);
  const size = Math.min(1, (1.35 * columns) / rows);
  const image = new ImageData(columns, rows);
  // One number for each point, with the bytes alpha, blue, green and red.
  const points = new Uint32Array(image.data.buffer);
  const tones = palette.tones.map((tone) => {
    const [red, green, blue] = channels(tone);
    return (255 << 24) | (blue << 16) | (green << 8) | red;
  });

  await pause();
  if (isOld()) return;
  const lightOf = PICTURES[picture]();
  let pieceStart = performance.now();
  for (let row = 0; row < rows; row++) {
    if (performance.now() - pieceStart > PIECE_MS) {
      await pause();
      if (isOld()) return;
      pieceStart = performance.now();
    }
    for (let column = 0; column < columns; column++) {
      const x = (column - columns * lightAt) / rows;
      const light = clamp(lightOf(x, row / rows, size, column, row)) * 14;
      const threshold = (PATTERN[(row & 7) * 8 + (column & 7)] + 0.5) / 64;
      points[row * columns + column] = tones[Math.min(14, Math.floor(light + threshold))];
    }
  }

  canvas.width = columns;
  canvas.height = rows;
  canvas.getContext("2d").putImageData(image, 0, 0);
}

let drawn = ""; // what the picture shows, or will show soon

/** Set the colors and draw the picture of the theme that `data-theme` of the page names. */
export function applyTheme() {
  const page = document.documentElement;
  const { background, accent, picture } = THEMES[page.dataset.theme];
  const palette = makePalette(background, accent);
  const { isDark } = palette;

  const colors = {
    bg: background,
    ink: palette.ink,
    soft: palette.soft,
    link: palette.link,
    card: palette.glass,
    over: palette.glassOver,
    raised: palette.raised,
    blue: accent,
    low: palette.accentLow,
    high: palette.accentHigh,
    onblue: palette.onAccent,
    rule: translucent(palette.ink, isDark ? 0.16 : 0.18),
    edge: isDark ? translucent(WHITE, 0.08) : translucent(accent, 0.16),
    "edge-top": translucent(WHITE, isDark ? 0.16 : 0.9),
    shade: isDark ? translucent(BLACK, 0.65) : translucent(mix(accent, BLACK, 0.35), 0.26),
    back: translucent(isDark ? WHITE : accent, isDark ? 0.1 : 0.16),
    back2: translucent(isDark ? WHITE : accent, isDark ? 0.05 : 0.08),
  };
  for (const [name, color] of Object.entries(colors)) page.style.setProperty(`--${name}`, color);
  page.style.colorScheme = isDark ? "dark" : "light"; // for light-dark(), scrollbars and fields

  const wanted = `${page.dataset.theme} ${innerWidth} ${innerHeight}`;
  if (wanted === drawn) return;
  drawn = wanted;
  const scene = document.getElementById("scene");
  scene.style.zoom = POINT_SIZE;
  const size = { width: innerWidth, height: innerHeight, lightAt: innerWidth < 760 ? 0.7 : 0.76 };
  drawPicture(scene, picture, palette, size, () => wanted !== drawn);
}

/** Draw the small picture of a theme for the settings, with the color of its buttons. */
export function drawTile(canvas, name) {
  const { background, accent, picture } = THEMES[name];
  const palette = makePalette(background, accent);
  const { accentLow, accentHigh } = palette;
  canvas.parentElement.style.setProperty(
    "--tile-button",
    `linear-gradient(120deg, ${accentLow}, ${accent} 52%, ${accentHigh})`,
  );
  const size = { width: 320, height: 190, lightAt: 0.7 }; // style.css makes it fit
  drawPicture(canvas, picture, palette, size, () => !canvas.isConnected);
}
