// Logical coordinates for the 16:9 composition. The last 14% is a transparent
// layer over the cached skyline, wide enough for the carriage and its sparks.
const WIDTH = 960, HEIGHT = 540, STREET = 442, PITCH = 69, FIRST = 36;
const MINT = "#63ffe6", GOLD = "#ffe995";
const {sin, PI} = Math;

export function localTime(timestamp) {
  const date = new Date(timestamp * 1000);
  return [date.getHours(), date.getMinutes()].map(n => String(n).padStart(2, "0")).join(":");
}

// Stable decoration across polls, window resizes and changes to nearby lots.
function noise(seed) {
  const n = sin(seed * 31.2792 + 18.2) * 7811.7;
  return n - Math.floor(n);
}

function gradient(g, top, bottom, colors) {
  const fill = g.createLinearGradient(0, top, 0, bottom);
  colors.forEach((c, i) => fill.addColorStop(i / (colors.length - 1), c));
  return fill;
}
function rect(g, x, y, w, h, color) {
  g.fillStyle = color;
  g.fillRect(x, y, w, h);
}
function line(g, x, y, right, bottom, color, width = 1) {
  g.beginPath();
  g.moveTo(x, y);
  g.lineTo(right, bottom);
  g.strokeStyle = color;
  g.lineWidth = width;
  g.stroke();
}
function disc(g, x, y, radius, color) {
  g.beginPath();
  g.arc(x, y, radius, 0, PI * 2);
  g.fillStyle = color;
  g.fill();
}
function polygon(g, points, color) {
  g.beginPath();
  points.forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y));
  g.closePath();
  g.fillStyle = color;
  g.fill();
}
function glow(g, x, y, r, color) {
  const fill = g.createRadialGradient(x, y, 0, x, y, r);
  fill.addColorStop(0, color);
  fill.addColorStop(1, color.slice(0, 7) + "00");
  rect(g, x-r, y-r, r*2, r*2, fill);
}
function star(g, x, y, r, color) {
  polygon(g, [[x,y-r],[x+r*.16,y-r*.15],[x+r*.78,y],[x+r*.16,y+r*.15],
    [x,y+r],[x-r*.16,y+r*.15],[x-r*.78,y],[x-r*.16,y-r*.15]], color);
}

function moon(g, {x, y, position}) {
  glow(g, x, y, 285, "#828bfd65");
  for (let i = 0; i < 510; i++) {
    const sx = WIDTH * noise(i + position*17), sy = 365 * noise(3*i + 132);
    if (sy < 141 && (sx < 285 || sx > 534)) continue;
    disc(g, sx, sy, .34 + noise(i+50)**4 * 1.32, i % 4 ? "#dbfaffbb" : "#91c3ebac");
    if (i % 24 === 0) star(g, sx, sy, 3 + noise(i)*4, "#dfebff");
  }
  g.save();
  g.translate(x, y);
  glow(g, 0, 0, 157, "#7bf1ff95");
  disc(g, 0, 0, 101, "#befbfb");
  const light = g.createRadialGradient(-40, -61, 4, 2, 1, 113);
  light.addColorStop(0, "#e3ffff");
  light.addColorStop(.57, "#9edbfb");
  light.addColorStop(.9, "#78a8e9");
  light.addColorStop(1, "#b7ecff");
  disc(g, 0, 0, 100, light);
  g.clip();
  for (let i = 0; i < 36; i++) {
    disc(g, noise(i+7)*201-100, noise(i+2)*200-100, 4 + noise(i*3)*24, "#4671c21f");
  }
  const craters = [[-53,-46,17],[-61,-13,7],[-23,-7,24],[13,11,9],[55,-51,13],
    [38,53,21],[-37,47,11],[-15,77,5],[70,-14,24],[8,-64,6],[-4,-71,3],[-71,32,4]];
  for (const [cx, cy, radius] of craters) {
    g.save();
    g.translate(cx, cy);
    g.rotate(-cx*cy / 6500);
    g.scale(1, 1 - (cx*cx + cy*cy) / 18000);
    disc(g, 0, 1, radius+1, "#deffff82");
    disc(g, 0, -1, radius, "#3660b966");
    disc(g, radius*.06, radius*.11, radius*.85, "#b6e3ff87");
    g.restore();
  }
  disc(g, 58, -21, 100, "#1b306a50");
  g.restore();
}

function sun(g, {x, y, position}) {
  const high = Math.abs(position - 6) <= 2, r = 109;
  glow(g, x, y, 250, high ? "#fed68499" : "#ff824ec9");
  g.save();
  g.beginPath();
  g.arc(x, y, r, 0, PI*2);
  g.clip();
  const fill = gradient(g, y-r, y+r, high ?
    ["#fffbc8","#ffcf69","#ff9470"] : ["#fff193","#ff8145","#ff4773"]);
  rect(g, x-r, y-r, 2*r, .84*r, fill);
  for (let i = 0; i < 12; i++) {
    rect(g, x-r, y-.16*r+i*.104*r, 2*r, (.098-i*.0068)*r, fill);
  }
  g.restore();
  for (let i = 0; i < 18; i++) {
    const a = WIDTH*noise(i*11+12), b = 142+noise(i+41)*148, w = 8+noise(i)*52;
    polygon(g, [[a-w,b],[a+w*.34,b-3-noise(i)*3],[a+w,b],[a,b+1]], "#ffe7ba35");
  }
}

// The far horizon, two high massifs and the lower, overlapping foothills.
// Widely spaced shoulders and shallow saddles set the shape at skyline scale.
const RIDGES = [
  [252,247,239,242,249,239,227,222,231,249,252,244,237,239,225,220,231],
  [283,269,258,249,237,224,220,211,195,189,192,203,208,206,220,238,248,
    261,266,249,231,226,217,215,202,219,231,248,230,225,242,253,260],
  [298,281,268,273,291,307,319,332,321,313,304,284,277,287,283,265,252]
];

export function ridgeProfile(layer, position) {
  const heights = RIDGES[layer], spacing = WIDTH / (heights.length - 1);
  const height = i => heights[Math.max(0, Math.min(heights.length - 1, i))];
  const seed = 71*layer + 13*position;
  const detail = t => {
    const n = Math.floor(t), f = t-n;
    return noise(seed+n)*(1-f) + noise(seed+n+1)*f - .5;
  };
  return Array.from({length:WIDTH/2+1}, (_, j) => {
    const x = 2*j, i = Math.floor(x/spacing), t = x/spacing-i;
    // Cubic interpolation keeps the crest continuous across the shoulders.
    const a = height(i-1), b = height(i), c = height(i+1), d = height(i+2);
    const y = b + .5*t*(c-a + t*(2*a-5*b+4*c-d + t*(3*(b-c)+d-a)));
    return [x, y + 7*detail(x/22) + 3*detail(x/7) + 1.2*detail(x/2)];
  });
}

function mountains(g, sky) {
  const {lunar, position} = sky;
  const ridges = lunar ? ["#425195","#242d65","#111c43"] : ["#592364","#381c55","#1d173c"];
  const light = lunar ? "#abdcff" : "#ef96ad";
  ridges.forEach((color, i) => {
    const points = ridgeProfile(i, position);
    g.save();
    polygon(g, [[0,450], ...points, [WIDTH,450]], color);
    g.clip();
    // Haze separates successive ranges. The nearest ridge stays darkest.
    const top = Math.min(...RIDGES[i]);
    rect(g, 0, top-8, WIDTH, 160, gradient(g, top, top+118,
      [light+(lunar ? "36" : "24"), color+"00", ridges[0]+"5c"]));
    if (i === 1) mountainFaces(g, points, sky.x, light, ridges[2]);
    g.beginPath();
    for (const [x,y] of points) g.lineTo(x,y);
    g.strokeStyle = light+(lunar ? "ad" : "66");
    g.lineWidth = 2;
    g.stroke();
    g.restore();
  });
}

function mountainFaces(g, points, sunX, light, shadow) {
  // Unequal spurs divide the broad slopes into bowls. Each tapers into the
  // nearer hills, with its illuminated side facing the sun or moon.
  for (const [x, foot, width, depth] of [
    [78,12,21,61], [152,86,54,84], [208,164,23,64], [236,138,81,105],
    [270,238,37,118], [286,304,15,58], [310,410,53,123], [382,424,23,77],
    [400,547,85,122], [604,534,46,81], [640,592,29,68], [690,561,90,123],
    [716,674,22,67], [730,806,43,99], [774,890,31,86], [856,813,32,60]
  ]) {
    const y = points[x/2][1], dx = foot-x;
    const shoulder = y+depth*.36;
    for (const side of [-1,1]) {
      const lit = (sunX-x)*side > 0;
      const tone = lit ? light : shadow;
      const spread = side*width;
      g.beginPath();
      g.moveTo(x,y-4);
      g.bezierCurveTo(x+dx*.32,shoulder, x+dx*.4,shoulder+6, foot,y+depth);
      g.bezierCurveTo(foot+spread,y+depth*.63, x+spread*.46,shoulder, x+spread,y-12);
      g.closePath();
      g.fillStyle = gradient(g,y,y+depth,[tone+(lit ? "31" : "80"),tone+(lit ? "13" : "38"),tone+"00"]);
      g.fill();
    }
  }
}

function landscape(g, sky) {
  const {lunar, position} = sky;
  const colors = lunar ?
    [["#101230","#292365","#7952a0"], ["#050b24","#0c2147","#225587"], ["#070e29","#1b2e64","#545994"]] :
    [["#221943","#96467b","#ff9266"], ["#13275c","#3c70b3","#ef96ad"], ["#171540","#532267","#e05978"]];
  const palette = colors[position < 4 ? 0 : position > 8 ? 2 : 1];
  rect(g, 0, 0, WIDTH, HEIGHT, gradient(g, 0, 330, palette));
  if (lunar) moon(g, sky);
  else sun(g, sky);

  mountains(g, sky);
  for (let i = 0; i < 65; i++) {
    const h = 45 + 105*noise(i+37);
    rect(g, 15*i, 444-h, 14+noise(i)*16, h, lunar ? "#0c1231" : "#161437");
    for (let y = 450-h; y < 429; y += 11) {
      if (noise(i*y) > .6) rect(g, i*15+3, y, 6, 3, lunar ? "#73cce67a" : "#ec88ee7a");
    }
  }
  const water = lunar ? ["#162c50","#0b1533","#080d21"] : ["#271b4c","#0c1031","#090e27"];
  rect(g, 0, STREET, WIDTH, HEIGHT-STREET, gradient(g, STREET, 531, water));
}

function barrier(g, x, y, scale = 1) {
  g.save();
  g.translate(x, y);
  g.scale(scale, scale);
  for (const post of [9,49]) {
    rect(g, post-2, -27, 4, 27, "#f6dfbb");
    rect(g, post-7, -3, 14, 3, "#b87f5d");
    glow(g, post, -33, 16, "#ff884356");
    disc(g, post, -33, 4, "#ffb461");
  }
  rect(g, 0, -27, 58, 15, "#ffc36c");
  for (let x = 0; x < 56; x += 14) {
    polygon(g, [[x,-12],[x+8,-27],[x+15,-27],[x+7,-12]], "#58304a");
  }
  line(g, 0, -27, 58, -27, "#fff1b2", 2);
  g.restore();
}

// Manchester silhouettes use the same 59-pixel lot and roof height as the
// generic tower. Coordinates below are relative to the front roof edge.
export const LANDMARKS = {
  cityHallPlaza({g, h, color, block, windows}) {
    block(4, 9, 39);
    windows(6, 10, 35, 20, 5);
    block(0, 29, 50);
    // Copper ridge, projecting gable and stepped upper stories.
    polygon(g, [[3,9],[10,-8],[42,-8],[52,1],[43,9]], "#51adad");
    polygon(g, [[3,9],[10,-8],[34,-8],[23,9]], "#96ebce");
    polygon(g, [[22,9],[34,-8],[46,9]], "#ffbb99");
    line(g, 3,9, 45,9, color, 2);
    rect(g, 0, 29, 50, h-29, "#f372654d");
    rect(g, 2, 29, 18, (h-29)*.37, "#ffd2ad54");
    rect(g, 26, 29, 12, h-29, "#ffd2ad40");
    windows(3, 31, 45, h, 7);
  },
  bradySullivanTower({g, h, color, block, windows, striped}) {
    const base = h*.68;
    const stone = gradient(g, 0, h, ["#e8edff","#8283aa"]);
    // Paired window banks leave a solid white spine above the low wings.
    block(10, 0, 31, base, stone);
    rect(g, 20, 0, 11, base, "#ffffff7a");
    if (striped) windows(12, 2, 27, base, 1);
    else {
      windows(11, 2, 9, base, 3, 8, "#18234e");
      windows(31, 2, 9, base, 3, 8, "#18234e");
    }
    block(5, base-9, 40, base+3, stone);
    block(0, base, 51, h, stone);
    for (let a = 2; a < 50; a += 4) rect(g, a, base+3, 2, h-base-3, "#141b42");
    rect(g, 22, base-10, 8, h-base+10, "#effaff");
    rect(g, 24, h-9, 4, 9, "#252543");
  },
  bradySullivanPlaza({g, h, color, block, windows}) {
    block(0, 4, 49, h, "#090d2b");
    // Dark curtain wall with five broad panes per floor and a deep fascia.
    windows(1, 18, 47, h, 5, 11, "#344380");
    polygon(g, [[11,18],[21,18],[42,h],[32,h]], "#86cbff22");
    for (let y = h-10; y >= 18; y -= 11) {
      line(g, 1,y, 48,y, color, 1.3);
      line(g, 49,y, 57,y-8, color);
    }
    rect(g, 8, 8, 33, 1.6, "#ffdb96");
    rect(g, 15, 12, 19, 1, "#c0d2ff");
    for (const x of [40,45]) line(g, x,-8, x,0, "#d5cbf9");
    for (const y of [-8,-5]) line(g, 40,y, 45,y, "#d5cbf9");
  },
  flagTower({g, h, color, block, windows}) {
    block(10, 4, 26);
    block(4, 17, 41);
    windows(6, 19, 37, h, 9, 8);
    line(g, 14,-8, 14,4, "#ffefcf", 1.4);
    polygon(g, [[15,-8],[25,-5],[15,-1]], "#ff695f");
    line(g, 15,-8, 25,-5, "#ffcdad");
    rect(g, 4, 17, 41, 1, color);
  },
  wideOffice({g, h, color, block, windows}) {
    block(4, 7, 43);
    windows(7, 13, 39, h, 4, 13);
    for (let x = 5; x < 48; x += 10) rect(g, x, 9, 1.5, h-9, "#d9bafa70");
    block(0, 0, 51, 9, "#352763");
    rect(g, 0, 6, 51, 2, color);
    polygon(g, [[0,9],[51,9],[47,14],[4,14]], "#100f30");
  },
  clockTower({g, h, color, block, windows, scale}) {
    const wings = Math.max(40, h*.52);
    block(0, wings, 51);
    windows(2, wings+2, 13, h, 2);
    windows(39, wings+2, 12, h, 2);
    block(16, 4, 20);
    windows(19, 34, 15, h, 3, 13);
    for (const x of [16,22,28,34]) {
      rect(g, x, 0, 2, 13, color);
      polygon(g, [[x,0],[x+1,-8],[x+2,0]], color);
    }
    rect(g, 16, 12, 20, 2, color);
    rect(g, 16, 32, 20, 2, color);
    // Keep the dial round even when the building is very short.
    g.translate(26, 23);
    g.scale(scale, 1);
    disc(g, 0,0, 8, "#191333");
    disc(g, 0,0, 6.6, "#fff1bb");
    if (scale > .4) {
      line(g, 0,0, -3,-2, "#191333", 1.5);
      line(g, 0,0, 3,-4, "#191333", 1.5);
    }
  }
};

function landmark(g, x, height, draw, {colors, color, striped, seed}) {
  // Compress the small version into the measured height, including the roof.
  const h = Math.max(56, height), scale = (height+8)/(h+8);
  g.save();
  g.translate(x, STREET-height-8);
  g.scale(1, scale);
  g.translate(0, 8);
  const face = gradient(g, 0, h, colors);

  function block(left, y, width, bottom = h, fill = face) {
    const right = left+width;
    rect(g, left, y, width, bottom-y, striped ? face : fill);
    polygon(g, [[right,y],[right+8,y-8],[right+8,bottom-8],[right,bottom]], "#120f32");
    polygon(g, [[left,y],[left+8,y-8],[right+8,y-8],[right,y]], color);
    line(g, left,y, left,bottom, color, 1.5);
    line(g, right,y, right,bottom, "#afbcff66");
  }

  function windows(left, y, width, bottom, columns, pitch = 10, pane = color) {
    const step = width/columns;
    const spacing = scale < .4 ? pitch*2 : pitch;
    for (let row = bottom-pitch+1, j = 0; row >= y; row -= spacing, j++) {
      if (striped) {
        rect(g, left, row, width, 3, "#9dd9ff");
        continue;
      }
      for (let a = 0; a < columns; a++) {
        const dim = pane === color && noise(seed+9*j+3*a) < .35;
        rect(g, left+a*step, row, step*.7, pitch*.57, dim ? "#17133b99" : pane);
      }
    }
  }

  draw({g, h, color, block, windows, scale, striped});
  g.restore();
}

function tower(g, x, height, {design, hue, striped, seed}) {
  const color = "hsl(" + hue + " 97% 71%)";
  const colors = ["hsl(" + hue + " 66% 49%)","#281958","#111338"];
  const style = {colors, color, striped, seed};
  const draw = LANDMARKS[design];
  if (draw) landmark(g, x, height, draw, style);
  else genericTower(g, x, height, style);
  reflection(g, x, color, seed);
}

function reflection(g, x, color, seed) {
  for (let n = 0; n < 9; n++) {
    g.globalAlpha = .38 * (1-n/9);
    rect(g, x+sin(n)*4, STREET+5+4*n, 48*noise(n+seed), 2, color);
  }
  g.globalAlpha = 1;
}

function genericTower(g, x, height, {colors, color, striped, seed}) {
  const top = STREET - height;
  if (height > 0) {
    rect(g, x, top, 48, height, gradient(g, top, STREET, colors));
    polygon(g, [[x+48,top],[x+59,top-8],[x+59,STREET-8],[x+48,STREET]], "#120f32");
    line(g, x, top, x, STREET, color, 1.7);
  }
  polygon(g, [[x,top],[x+11,top-8],[x+59,top-8],[x+48,top]], color);
  for (let y = STREET-11, j = 0; y >= top+3; y -= 10, j++) {
    if (striped) rect(g, x+4, y, 40, 3, "#9dd9ff");
    else for (let a = 0; a < 4; a++) {
      rect(g, x+5+a*10, y, 6, 4, noise(seed+9*j+3*a) > .42 ? color : "#16134680");
    }
    line(g, x+50, y-1, x+56, y-5, color, 1.2);
  }
}

function finished(g, frame, scale) {
  frame.lots.forEach(({average, peak, recovered, design}, i) => {
    const x = FIRST + i * PITCH;
    if (average === null) return barrier(g, x, STREET);
    if (average === 0) {
      polygon(g, [[x,441],[x+11,433],[x+59,433],[x+48,441]], "#70ebf8");
      glow(g, x+27, 435, 26, "#72f4ff4b");
      g.fillStyle = "#beffff";
      g.font = "bold 26px system-ui";
      g.textAlign = "center";
      g.fillText("0", x+28, 426);
    } else {
      const hue = recovered ? 197 : 215 + 126 * average / frame.maximum;
      tower(g, x, average*scale, {design, hue, striped:recovered, seed:frame.end/300+i});
    }
    if (peak > 0) {
      const lamp = STREET - peak*scale - 4, mid = x+30;
      line(g, mid, STREET-average*scale-4, mid, lamp, "#ffeaad", 1.7);
      glow(g, mid, lamp, 15, "#ff9f26ab");
      disc(g, mid, lamp, 5, "#a35137");
      disc(g, mid, lamp, 3.9, GOLD);
    }
  });
}

function captions(g, frame, running) {
  g.fillStyle = "#f3f4ff";
  g.font = "550 18px system-ui";
  for (let i = 0; i <= 4; i++) {
    g.textAlign = i === 0 ? "left" : i === 4 ? "right" : "center";
    g.fillText(localTime(frame.end - (4-i)*900), FIRST + i*3*PITCH, 484);
  }
  const recovery = frame.lots.some(lot => lot.recovered);
  g.textAlign = "left";
  g.font = "550 20px system-ui";
  barrier(g, FIRST, 532, .56);
  g.fillText("Missing", 78, 524);
  const mean = recovery ? 222 : 314, peak = recovery ? 644 : 582;
  rect(g, mean, 507, 15, 18, gradient(g, 507, 525, ["#ff82cf","#8c89ff"]));
  g.fillText("5 min avg", mean+24, 524);
  if (recovery) {
    for (let i = 0; i < 4; i++) rect(g, 436, 507+i*5, 16, 3, "#9dd9ff");
    g.fillText("Recovered", 461, 524);
  }
  disc(g, peak, 517, 5, GOLD);
  g.fillText("Peak", peak+15, 524);
  g.fillStyle = MINT;
  g.textAlign = "right";
  g.fillText(running ? "Printing" : "Parked", 923, 524);
}

// Each row starts a new perimeter at a fraction of the reference energy,
// followed by the left edge and width in the landmark's 59-unit lot.
const STAGES = {
  generic: [[0,0,48]],
  clockTower: [[0,0,51],[.48,16,20]],
  bradySullivanTower: [[0,0,51],[.32,10,31]],
  bradySullivanPlaza: [[0,0,49]],
  flagTower: [[0,4,41],[.78,10,26]],
  cityHallPlaza: [[0,0,50],[.72,4,39],[.91,10,28]],
  wideOffice: [[0,4,43],[.88,0,51]]
};

// Height and reference both use kWh × 12. Compute the sections before
// applying the changing skyline scale, including during the growth tween.
export function printSections(design, height, reference) {
  const stages = STAGES[design] ?? STAGES.generic;
  const sections = [];
  for (const [start, left, width] of stages) {
    const bottom = start === 0 ? 0 : start * reference;
    const below = sections.at(-1);
    if (below && height <= bottom) break;
    if (below) below.top = bottom;
    // Ease the outline inward (or outward for the overhang) over a shallow
    // shoulder. The tip and the roof use the same moving corners.
    const f = below ? Math.min(1, (height - bottom) / (.04 * reference)) : 1;
    sections.push({bottom, top:height, depth:stages === STAGES.generic ? 11 : 8,
      left:below ? below.left + f * (left - below.left) : left,
      width:below ? below.width + f * (width - below.width) : width});
  }
  return sections;
}

// One lap at constant distance per radian. Project the receding edges up
// and to the right. Size varies only during travel toward or away from us.
export function headPosition({left, width, depth}, phase) {
  const side = Math.hypot(depth, 8);
  const distance = (phase / (2 * PI) % 1) * 2 * (width + side);
  let along, back;
  if (distance < width) {
    along = distance;
    back = 0;
  } else if (distance < width + side) {
    along = width;
    back = (distance - width) / side;
  } else if (distance < 2 * width + side) {
    along = 2 * width + side - distance;
    back = 1;
  } else {
    along = 0;
    back = (2 * (width + side) - distance) / side;
  }
  return {x:left + along + depth * back, y:-8 * back, size:1.2 - .2 * back};
}

function printSection(g, section, scale, design) {
  const {left, width, bottom, top, depth} = section;
  const right = left + width, y = -top * scale, base = -bottom * scale;
  const face = gradient(g, y, base, ["#32baa5","#126175","#0c253e"]);
  rect(g, left, y, width, base-y, face);
  polygon(g, [[right,y],[right+depth,y-8],[right+depth,base-8],[right,base]], "#0c2241");
  line(g, left,y, left,base, MINT, 1.6);
  line(g, right,y, right,base, "#40d1cc", 1);
  // Courses stay fixed to the lower edge while this section grows.
  for (let row = base-8; row >= y+3; row -= 9) {
    rect(g, left+3, row, width-6, 3, "#74ffdc");
    line(g, right+2,row, right+depth-2,row-8+32/depth, "#35949b", 1.5);
  }
  if (design === "bradySullivanTower" && bottom > 0) {
    rect(g, 20, y, 11, base-y, "#acefe9");
  } else if (design === "clockTower" && bottom > 0 && base-y > 20) {
    disc(g, 26, y+11, 9, "#102947");
    disc(g, 26, y+11, 7, "#ccfff5");
    line(g, 26,y+11, 26,y+6, "#102947", 1.5);
    line(g, 26,y+11, 22,y+13, "#102947", 1.5);
  }
  polygon(g, [[left,y],[left+depth,y-8],[right+depth,y-8],[right,y]], "#298e92");
  line(g, left,y, right,y, MINT, 2);
  line(g, right,y, right+depth,y-8, "#62d4ce", 1.6);
  line(g, left,y, left+depth,y-8, "#b4ffef", 1.4);
  line(g, left+depth,y-8, right+depth,y-8, "#67cecd", 1);
}

function nozzle(g, roof, phase, power, sparks, railTop) {
  const parked = !(power > 0);
  const {x, y, size} = parked ? {x:52, y:-25, size:1} : headPosition(roof, phase);
  // The carriage scales about the tip. The guide rails always reach the
  // top of the scene, even on the closest pass.
  g.translate(x, y);
  g.scale(size, size);
  for (const side of [-1,1]) {
    line(g, 9*side, (railTop-y)/size, 9*side, -42, "#221331", 7);
    line(g, 9*side+1, (railTop-y)/size, 9*side+1, -42, "#8b89ba", 2);
  }
  // Bevels keep the same light direction as the buildings below.
  polygon(g, [[-29,-68],[-23,-73],[29,-73],[23,-68]], "#8b96c2");
  polygon(g, [[23,-68],[29,-73],[29,-34],[23,-29]], "#161631");
  rect(g, -29,-68, 52,39, gradient(g,-68,-29,["#444876","#181735","#0f1533"]));
  rect(g, -25,-64, 44,9, parked ? "#8392bb" : "#ffac53");
  rect(g, -25,-64, 44,2, parked ? "#ced3f8" : "#ffe398");
  for (let i = 0; i < 5; i++) rect(g, -23+i*9,-50, 4,14, "#636e99");
  polygon(g, [[-15,-29],[15,-29],[4,-4],[-4,-4]], "#ff9d52");
  polygon(g, [[5,-29],[15,-29],[4,-4],[1,-4]], "#b64a39");
  line(g, -10,-27, -3,-9, "#ffdf94", 2);
  rect(g, -4,-5, 8,4, "#ffda7e");
  if (parked) return;
  glow(g, 0,0, sparks === null ? 14 : 31, "#72ffd6bc");
  disc(g, 0,0, 2.2, "#efffff");
  if (sparks === null) return;
  star(g, 0,0, 13, "#efffff");
  for (let j = 0; j < 18; j++) {
    const a = (noise(j) + sparks * 1.3) % 1;
    disc(g, (noise(j+9)-.5)*60*a, -140*a*(1-a), 2.3*(1-a), "#b1fff4");
  }
}

export function createSkyline(canvas, printer, sky) {
  const background = document.createElement("canvas");
  const scene = canvas.getContext("2d"), active = printer.getContext("2d");
  let previous, scale = 1;
  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return false;
    const ratio = Math.min(devicePixelRatio || 1, 1920/w, 1080/h);
    const width = Math.round(w * ratio), height = Math.round(h * ratio);
    if (background.width === width && background.height === height && previous) return false;
    canvas.width = background.width = width;
    printer.width = Math.round(width * .14);
    canvas.height = printer.height = background.height = height;
    const skyLayer = background.getContext("2d");
    skyLayer.scale(width/WIDTH, height/HEIGHT);
    landscape(skyLayer, sky);
    scene.scale(width/WIDTH, height/HEIGHT);
    active.scale(printer.width/(WIDTH*.14), height/HEIGHT);
    active.translate(-WIDTH*.86, 0);
    previous = null;
    return true;
  }
  function paint(frame, running) {
    const signature = frame && JSON.stringify([frame.end, frame.maximum, frame.lots, running]);
    if (previous && signature === previous) return;
    previous = signature;
    scene.drawImage(background, 0, 0, WIDTH, HEIGHT);
    const description = sky.lunar ? "Moonlit city. " : "Sunlit city. ";
    if (!frame) {
      canvas.setAttribute("aria-label", description + "Waiting for the first graph response.");
      return;
    }
    scale = 278 / frame.maximum;
    finished(scene, frame, scale);
    captions(scene, frame, running);
    const history = frame.lots.map(({average, peak, recovered}, i) => {
      const end = localTime(frame.end - (11-i)*300);
      if (average === null) return end + " missing";
      return end + (recovered ? " recovered" : "") + " average " + average.toFixed(2) +
        (peak === null ? "" : ", peak " + peak.toFixed(2));
    });
    canvas.setAttribute("aria-label", description + "Five-minute intervals ending at local time in kW. " + history.join(". "));
  }
  function print(height, phase, power, sparks, design, reference) {
    active.clearRect(0, 0, WIDTH, HEIGHT);
    const x = FIRST + 12*PITCH;
    const sections = printSections(design, height, reference);
    reflection(active, x, MINT, 12);
    active.save();
    active.translate(x, STREET);
    for (const section of sections) printSection(active, section, scale, design);
    active.translate(0, -height*scale);
    nozzle(active, sections.at(-1), phase, power, sparks, height*scale-STREET);
    active.restore();
  }
  return {resize, paint, print};
}
