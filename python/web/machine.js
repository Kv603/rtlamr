// The board is laid out in 960 × 540 design units. A contact is one
// marble radius and one pin radius above the centre of each pin.
const OUTLET = 687;
const ROUTES = ["LLLRRLR", "RRRLRRL", "LRLLRLR", "RLRRLLR", "LLLLRLR",
                "RRRLRLL", "LRRLLLR", "RLLRRRL", "LLRRLRR", "RRLRLRR"];
export const DROP_SECONDS = 2.6;

// The artwork and every marble (including its trail) share one set of pins.
export function createPins(random = Math.random) {
  const rows = [], pool = [];
  for (let row = 0; row < 7; row++) {
    const pins = new Map();
    for (let j = -row; j <= row; j += 2) {
      if (Math.abs(j) > 5) continue;
      const pin = {x:OUTLET + j*39, y:101 + row*43, steel:false};
      pins.set(pin.x, pin);
      pool.push(pin);
    }
    rows.push(pins);
  }
  const count = Math.round(pool.length / 5);
  for (let i = 0; i < count; i++) {
    const [pin] = pool.splice(Math.floor(random() * pool.length), 1);
    pin.steel = true;
  }
  return rows;
}

// Each hop travels between two contacts. The final hop clears
// the divider, then the marble drops behind the lip of the collection slot.
export function dropPosition(index, age, pins) {
  if (age < .3) return [OUTLET, -15 + 200*age + 400*age*age];
  const route = ROUTES[index % ROUTES.length];
  let x = OUTLET;
  for (let row = 0; row < 7; row++) {
    const dx = route[row] === "R" ? 39 : -39;
    const t = (age - .3) / .3 - row;
    if (t < 1) {
      const y = 81 + 43*row;
      // Blend the extra lift back into the arc by mid-hop. This preserves
      // clearance on reversals even when marbles arrive 0.2 seconds apart.
      const lift = pins?.[row].get(x).steel ? 30*t*Math.max(0, 1-2*t)**2 : 0;
      return [x + dx*t, y + (row === 6 ? 56 : 43)*t - 75*t*(1-t) - lift];
    }
    x += dx;
  }
  return [x, 395 + 272*(age - 2.4)];
}

const {PI, sin, cos, sqrt} = Math;
const TURN = 2 * PI, CX = 224, CY = 278, LIFT = 156;
const COLORS = ["#ff6179", "#52ffe3", "#ffa532", "#8baaff"];
const BRASS = ["#ffeba2", "#e4a55e", "#934420", "#ffcd74"];
const STEEL = ["#ffffff", "#c9d9e9", "#52687f", "#e4f2ff"];
const MOUTH = [CX - LIFT / Math.SQRT2, CY - LIFT / Math.SQRT2];

function gradient(g, x, y, dx, dy, colors = BRASS) {
  const fill = g.createLinearGradient(x, y, x+dx, y+dy);
  colors.forEach((color, i) => fill.addColorStop(i / (colors.length-1), color));
  return fill;
}
function disk(g, x, y, radius, fill) {
  g.beginPath();
  g.arc(x, y, radius, 0, TURN);
  g.fillStyle = fill;
  g.fill();
}
function ring(g, x, y, radius, color, width, start = 0, end = TURN) {
  g.beginPath();
  g.arc(x, y, radius, start, end);
  g.lineWidth = width;
  g.strokeStyle = color;
  g.stroke();
}
function line(g, x, y, endX, endY, color, width) {
  g.beginPath();
  g.moveTo(x,y);
  g.lineTo(endX,endY);
  g.strokeStyle = color;
  g.lineWidth = width;
  g.stroke();
}
function glow(g, x, y, radius, color) {
  const light = g.createRadialGradient(x,y,0,x,y,radius);
  light.addColorStop(0, color);
  light.addColorStop(1, color.slice(0,7) + "00");
  g.fillStyle = light;
  g.fillRect(x-radius, y-radius, 2*radius, 2*radius);
}
function bar(g, x, y, endX, endY, width) {
  line(g, x, y+3, endX, endY+3, "#01171e", width+3);
  line(g, x, y, endX, endY, "#8c4826", width);
  line(g, x, y-2, endX, endY-2, "#f5b064", width*.61);
  line(g, x, y-width*.35, endX, endY-width*.35, "#ffe9a5", 1.6);
}
function rivet(g, x, y, radius) {
  disk(g, x, y+2, radius+1, "#011523");
  disk(g, x, y, radius, gradient(g, x, y-radius, 0, 2*radius));
  line(g, x-radius*.43, y-radius*.3, x+radius*.43, y+radius*.3, "#6c3422", 1.4);
}
function marble(g, color) {
  glow(g,0,0,31,color+"70");
  disk(g,.7,2.5,13,"#001b2699");
  const glass = g.createRadialGradient(-3,-4,0,0,0,12);
  glass.addColorStop(0,"#fff9dc");
  glass.addColorStop(.26,color);
  glass.addColorStop(.72,color+"c5");
  glass.addColorStop(1,"#fffcdf");
  disk(g,0,0,12,glass);
  disk(g,-3.7,-5.4,2.5,"#fffdf2");
  ring(g,0,0,9.3,"#ffffffa0",1.6,.23,1.29);
}

function paddles(g) {
  disk(g,0,0,181,"#031b22");
  ring(g,0,0,LIFT,"#12444b",34);
  const cup = gradient(g,0,-20,0,38);
  for (let i = 0; i < 12; i++) {
    g.rotate(TURN / 12);
    bar(g,106,-8,156,-23,12);
    ring(g,LIFT,0,18,"#77361f",9,-PI*1.08,.07);
    ring(g,LIFT,0,18,cup,6,-PI*1.08,.07);
    ring(g,LIFT,0,15,"#ffecae",1.8,-PI*1.08,.07);
    rivet(g,126,-10,4.6);
  }
}

// All wheels share a tooth pitch. One tooth adds four design units to
// the pitch radius, so a meshing pair's centres are 4 * (a + b) apart.
function gear(g, teeth) {
  const r = teeth * 4, pitch = TURN / teeth;
  const wheel = teeth === 48;
  if (wheel) paddles(g);
  g.beginPath();
  for (let i = 0; i < teeth; i++) {
    for (const [offset, depth] of [[-.325,-9],[-.15,7],[.15,7],[.325,-9]]) {
      const angle = (i + offset) * pitch;
      g.lineTo((r+depth)*cos(angle), (r+depth)*sin(angle));
    }
  }
  g.closePath();
  const bore = r - (wheel ? 19 : 17);
  g.moveTo(bore,0);
  g.arc(0,0,bore,0,TURN);
  g.fillStyle = gradient(g,-r,-r,2*r,2*r,["#ffe8a4","#cf8144","#ffc774","#914322","#f3a15a"]);
  g.fill("evenodd");
  g.strokeStyle = "#fbd58f";
  g.lineWidth = 1;
  g.stroke();
  ring(g,0,0,r-11,"#ffdf8a",2);
  ring(g,0,0,r-15,"#86411f",2);
  if (wheel) return;
  const spokes = teeth > 12 ? 6 : 4;
  for (let i = 0; i < spokes; i++) {
    const a = i * TURN / spokes;
    bar(g,0,0,(r-13)*cos(a),(r-13)*sin(a),teeth > 12 ? 10 : 7);
  }
  disk(g,0,0,r*.32,gradient(g,0,-r*.32,0,r*.64));
  disk(g,0,0,r*.21,"#082732");
  rivet(g,0,0,r*.12);
}

function dial(g) {
  disk(g,0,0,116,gradient(g,-85,-100,165,184,["#154b4d","#021b24","#041420"]));
  ring(g,0,0,117,gradient(g,0,-118,0,236),7);
  ring(g,0,0,110,"#ffde9185",1.4);
  ring(g,0,0,87,"#84fff337",1);
  for (let j = 0; j < 72; j++) {
    const a = j*TURN/72, major = j % 6 === 0, d = major ? 94 : 101;
    line(g,d*cos(a),d*sin(a),105*cos(a),105*sin(a),major ? "#ffc779" : "#609084",major ? 2.6 : 1.25);
  }
}

function board(g, pins) {
  g.fillStyle = gradient(g,0,0,870,480,["#041e25","#0e4348","#06192c"]);
  g.fillRect(0,0,960,540);
  for (let x = 0; x < 1290; x += 14) line(g,x,0,x-310,540,"#81efe608",2);
  glow(g,692,207,315,"#159e8960");
  glow(g,CX,CY,260,"#01857342");
  for (const row of pins) {
    for (const {x,y,steel} of row.values()) {
      disk(g,x,y+4,9,"#031923");
      disk(g,x,y,8,gradient(g,x,y-8,0,16,steel ? STEEL : BRASS));
      disk(g,x-1,y-2,3,steel ? "#ffffff" : "#ffe6a8");
    }
  }
  for (const side of [-1,1]) {
    const x = OUTLET + side*230;
    bar(g,x,270,x-side*23,350,9);
    rivet(g,x,270,6);
    rivet(g,x-side*23,350,6);
  }
  for (let j = -6; j <= 6; j += 2) {
    const x = OUTLET + 39*j;
    bar(g,x,396,x,446,6);
    if (j < 6) {
      g.fillStyle = gradient(g,0,400,0,43,["#03192313","#01151f"]);
      g.fillRect(x+3,400,72,43);
    }
  }
  bar(g,OUTLET-234,447,OUTLET+234,447,10);
  g.fillStyle = gradient(g,OUTLET,433,0,19);
  g.fillRect(OUTLET-240,433,480,19);
}

function tubing(g) {
  for (const [width,color] of [[42,"#04191f"],[38,"#ebb16c"],[34,"#155562"],[29,"#062934"]]) {
    g.beginPath();
    g.moveTo(...MOUTH);
    g.quadraticCurveTo(167,114,167,65);
    g.lineTo(167,-12);
    g.moveTo(OUTLET,-12);
    g.lineTo(OUTLET,48);
    g.strokeStyle = color;
    g.lineWidth = width;
    g.stroke();
  }
}
function foreground(g) {
  // The solid intake conceals the return until a scoop picks up the marble.
  g.fillStyle = gradient(g,CX-26,0,52,0);
  g.fillRect(CX-26,449,52,93);
  for (const y of [450,516]) {
    g.fillStyle = gradient(g,0,y,0,13);
    g.fillRect(CX-33,y,66,13);
  }
  for (const [x,y] of [[167,64],[OUTLET,47]]) {
    line(g,x-11,0,x-11,y,"#bdfff98a",3);
    for (const d of [10,y]) {
      g.fillStyle = gradient(g,x,d-5,0,11);
      g.fillRect(x-23,d-5,46,11);
      line(g,x-21,d-4,x+21,d-4,"#fff4a7",1.8);
    }
  }
  g.save();
  g.translate(...MOUTH);
  g.rotate(PI/4);
  for (const y of [-24,-11]) {
    g.fillStyle = gradient(g,0,y,0,9);
    g.fillRect(-24,y,48,9);
  }
  g.restore();
}

// The marble that enters a scoop will leave the overhead outlet ten
// scoop advances later. Its colour follows it along the concealed run.
function lift(position, drawBall) {
  for (let n = Math.floor(position)-6; n <= Math.floor(position)+1; n++) {
    const step = position - n, index = n+10;
    if (step < 0) {
      if (step > -.36) drawBall(index, CX, CY+LIFT-step*110);
    } else if (step < 4.5) {
      const angle = PI/2 + step*TURN/12;
      drawBall(index, CX + LIFT*cos(angle), CY + LIFT*sin(angle));
    } else if (step < 5.8) {
      const t = (step-4.5)/1.3, u = 1-t;
      drawBall(index, MOUTH[0]*u*u + 167*(1-u*u), MOUTH[1]*u*u + 228*u*t + 65*t*t);
    } else if (step < 6.64) {
      drawBall(index, 167, 65-100*(step-5.8));
    }
  }
}

function falling(g, drop, now, drawBall, pins) {
  const age = now - drop.born, color = COLORS[drop.index % COLORS.length];
  const [x,y] = dropPosition(drop.index,age,pins);
  if (age >= .3 && age < 2.4) {
    for (let j = 5; j > 0; j--) {
      const [px,py] = dropPosition(drop.index,age-j*.017,pins);
      disk(g,px,py,11-j*1.4,color+"60");
    }
    const contact = (age/.3) % 1;
    if (contact < .25) ring(g,x,y+20,10+48*contact,color+"9c",2);
  }
  drawBall(drop.index,x,y);
}

export function createMachine(canvas) {
  const g = canvas.getContext("2d");
  const pins = createPins();
  let background, hub, gears, balls;

  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return false;
    const scale = Math.min(w/960 * (devicePixelRatio || 1), 2);
    const width = Math.round(960*scale), height = Math.round(540*scale);
    if (background && canvas.width === width && canvas.height === height) return false;
    canvas.width = width;
    canvas.height = height;
    g.scale(width/960,height/540);

    // Rasterize the stationary board and moving parts once at display size.
    function layer(w, h, paint, centered = false) {
      const image = document.createElement("canvas");
      image.width = Math.ceil(w*scale);
      image.height = Math.ceil(h*scale);
      const ctx = image.getContext("2d");
      ctx.scale(image.width/w, image.height/h);
      if (centered) ctx.translate(w/2,h/2);
      paint(ctx);
      return image;
    }
    background = layer(960,540,ctx => board(ctx,pins));
    hub = layer(246,246,dial,true);
    balls = COLORS.map(color => layer(64,64,ctx => marble(ctx,color),true));
    gears = [];
    function add(x, y, teeth, drive, speed, offset) {
      const size = teeth*8 + 20;
      const image = layer(size,size,ctx => gear(ctx,teeth),true);
      const part = {x,y,teeth,drive,speed,offset,size,image};
      gears.push(part);
      return part;
    }
    function mesh(parent, teeth, dy, direction = 1) {
      const distance = 4 * (teeth + parent.teeth);
      const dx = direction * sqrt(distance*distance - dy*dy);
      const axis = Math.atan2(dy,dx), ratio = parent.teeth/teeth;
      // Place a gap opposite the driving tooth, then counter-rotate.
      const offset = axis + PI + PI/teeth - ratio*(parent.offset-axis);
      return add(parent.x+dx, parent.y+dy, teeth, parent.drive, -ratio*parent.speed, offset);
    }
    const wheel = add(CX,CY,48,"position",1/12,0);
    const pinion = mesh(wheel,18,-154);
    mesh(mesh(pinion,10,-56),7,8);
    const right = add(766+sqrt(96**2-47**2),103,16,"rightTurns",-1,0);
    mesh(right,8,-47,-1);
    return true;
  }

  function drawBall(index, x, y) {
    g.drawImage(balls[index % balls.length],x-32,y-32,64,64);
  }
  function draw(flow, now) {
    if (!background) return;
    g.drawImage(background,0,0,960,540);
    for (const {x,y,drive,offset,speed,image,size} of gears) {
      g.save();
      g.translate(x,y);
      g.rotate(offset + speed*flow[drive]*TURN);
      g.drawImage(image,-size/2,-size/2,size,size);
      g.restore();
    }
    g.drawImage(hub,CX-123,CY-123,246,246);
    tubing(g);
    lift(flow.position,drawBall);
    g.save();
    g.beginPath();
    g.rect(OUTLET-234,0,468,433);
    g.clip();
    for (const drop of flow.drops) falling(g,drop,now,drawBall);
    g.restore();
    foreground(g);
  }
  return {resize, draw};
}
