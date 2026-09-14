/**
 * Процедурни настилки, нарисувани в <canvas> при зареждане.
 *
 * Нарочно без файлове с текстури: viewer-ът трябва да работи офлайн и да
 * се побира в архива за предаване. Всяка настилка се рисува върху плочка
 * от 2 x 2 метра, която после се повтаря по пода.
 */
import * as THREE from 'three';

export const FLOORS = [
  {id: 'none',     name: 'Без покритие'},
  {id: 'parquet',  name: 'Паркет, дъб'},
  {id: 'herring',  name: 'Паркет, рибена кост'},
  {id: 'tiles',    name: 'Плочки, 50 см'},
  {id: 'terrazzo', name: 'Терацо'},
  {id: 'concrete', name: 'Бетон'},
];

const TILE_PX = 512;      // разделителна способност на плочката
const TILE_METERS = 2;    // колко метра от пода покрива тя

function canvas2d(){
  const element = document.createElement('canvas');
  element.width = element.height = TILE_PX;
  return [element, element.getContext('2d')];
}

/** Псевдослучайно, но повторимо — един и същ под изглежда еднакво всеки път. */
function seeded(seed){
  let state = seed;
  return () => {
    state = (state * 1664525 + 1013904223) % 4294967296;
    return state / 4294967296;
  };
}

function noise(ctx, amount, alpha){
  const image = ctx.getImageData(0, 0, TILE_PX, TILE_PX);
  const random = seeded(7);
  for(let i = 0; i < image.data.length; i += 4){
    const delta = (random() - 0.5) * amount;
    image.data[i]     = Math.min(255, Math.max(0, image.data[i] + delta));
    image.data[i + 1] = Math.min(255, Math.max(0, image.data[i + 1] + delta));
    image.data[i + 2] = Math.min(255, Math.max(0, image.data[i + 2] + delta));
    image.data[i + 3] = Math.round(image.data[i + 3] * alpha);
  }
  ctx.putImageData(image, 0, 0);
}

function plank(ctx, x, y, width, height, random){
  const tone = 148 + random() * 40;
  ctx.fillStyle = `rgb(${tone | 0}, ${(tone * 0.79) | 0}, ${(tone * 0.56) | 0})`;
  ctx.fillRect(x, y, width, height);

  ctx.strokeStyle = `rgba(90, 62, 38, ${0.10 + random() * 0.12})`;
  ctx.lineWidth = 1;
  for(let i = 0; i < 4; i++){
    const offset = y + height * (0.2 + random() * 0.6);
    ctx.beginPath();
    ctx.moveTo(x, offset);
    ctx.bezierCurveTo(x + width * 0.3, offset + 2, x + width * 0.6, offset - 2, x + width, offset);
    ctx.stroke();
  }
  ctx.strokeStyle = 'rgba(60, 40, 24, 0.45)';
  ctx.strokeRect(x + 0.5, y + 0.5, width - 1, height - 1);
}

const PAINTERS = {
  parquet(ctx){
    const random = seeded(11);
    const rows = 8, height = TILE_PX / rows;
    for(let row = 0; row < rows; row++){
      const width = TILE_PX / 2;
      const shift = (row % 2) * width / 2;
      for(let x = -width; x < TILE_PX + width; x += width){
        plank(ctx, x + shift, row * height, width, height, random);
      }
    }
  },

  herring(ctx){
    const random = seeded(23);
    ctx.fillStyle = '#a9855c';
    ctx.fillRect(0, 0, TILE_PX, TILE_PX);
    const length = TILE_PX / 4, width = length / 3;
    for(let row = -2; row < 10; row++){
      for(let col = -2; col < 10; col++){
        ctx.save();
        ctx.translate(col * length * 0.72, row * length * 0.72 + (col % 2) * length * 0.36);
        ctx.rotate(((col + row) % 2 ? 45 : -45) * Math.PI / 180);
        plank(ctx, 0, 0, length, width, random);
        ctx.restore();
      }
    }
  },

  tiles(ctx){
    const cells = 4, size = TILE_PX / cells;   // 50 см при плочка от 2 м
    ctx.fillStyle = '#4a4744';
    ctx.fillRect(0, 0, TILE_PX, TILE_PX);
    const random = seeded(5);
    for(let row = 0; row < cells; row++){
      for(let col = 0; col < cells; col++){
        const tone = 222 + random() * 14;
        ctx.fillStyle = `rgb(${tone | 0}, ${(tone - 3) | 0}, ${(tone - 8) | 0})`;
        ctx.fillRect(col * size + 3, row * size + 3, size - 6, size - 6);
      }
    }
    noise(ctx, 10, 1);
  },

  terrazzo(ctx){
    ctx.fillStyle = '#e8e5df';
    ctx.fillRect(0, 0, TILE_PX, TILE_PX);
    const random = seeded(17);
    const colours = ['#3a3a38', '#8d8377', '#c2b7a6', '#5f6b5a', '#b9b2a6'];
    for(let i = 0; i < 900; i++){
      ctx.fillStyle = colours[(random() * colours.length) | 0];
      ctx.save();
      ctx.translate(random() * TILE_PX, random() * TILE_PX);
      ctx.rotate(random() * Math.PI);
      const w = 3 + random() * 11, h = 2 + random() * 7;
      ctx.beginPath();
      ctx.ellipse(0, 0, w / 2, h / 2, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }
  },

  concrete(ctx){
    ctx.fillStyle = '#b4b1ab';
    ctx.fillRect(0, 0, TILE_PX, TILE_PX);
    noise(ctx, 46, 1);
    const random = seeded(31);
    ctx.strokeStyle = 'rgba(120, 117, 112, 0.35)';
    for(let i = 0; i < 30; i++){
      ctx.beginPath();
      ctx.arc(random() * TILE_PX, random() * TILE_PX, 20 + random() * 90, 0, Math.PI * 2);
      ctx.stroke();
    }
  },
};

/**
 * @param {string} id          коя настилка
 * @param {number} sizeMeters  колко метра е дългата страна на пода
 * @returns {THREE.CanvasTexture|null}  null означава „без покритие"
 */
export function makeFloorTexture(id, sizeMeters = 8){
  const painter = PAINTERS[id];
  if(!painter) return null;

  const [element, ctx] = canvas2d();
  painter(ctx);

  const texture = new THREE.CanvasTexture(element);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  const repeat = Math.max(1, sizeMeters / TILE_METERS);
  texture.repeat.set(repeat, repeat);
  texture.anisotropy = 8;
  return texture;
}
