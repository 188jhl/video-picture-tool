/**
 * 去水印计算放在独立线程里跑，界面涂抹时不会卡。
 * 只接收一块待处理区域和对应的蒙版，算完把像素传回去。
 */
import { processWatermarkRoi, processFullImageTiledWatermark } from './wm-core.js';

self.onmessage = (event) => {
  const msg = event.data;
  try {
    if (msg.type === 'roi') {
      const rgba = new Uint8ClampedArray(msg.rgbaBuffer);
      const mask = new Uint8Array(msg.maskBuffer);
      const result = processWatermarkRoi(rgba, mask, msg.rw, msg.rh, msg.maskW, msg.maskH, msg.options);
      self.postMessage({ ok: true, jobId: msg.jobId, rgbaBuffer: rgba.buffer, result }, [rgba.buffer]);
      return;
    }
    if (msg.type === 'tiled') {
      const rgba = new Uint8ClampedArray(msg.rgbaBuffer);
      const result = processFullImageTiledWatermark(rgba, msg.w, msg.h, msg.polarity, msg.sensitivity);
      self.postMessage({ ok: true, jobId: msg.jobId, rgbaBuffer: rgba.buffer, result }, [rgba.buffer]);
      return;
    }
    self.postMessage({ ok: false, jobId: msg.jobId, error: '未知的处理类型' });
  } catch (err) {
    self.postMessage({ ok: false, jobId: msg.jobId, error: (err && err.message) || String(err) });
  }
};
