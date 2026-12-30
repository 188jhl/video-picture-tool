/**
 * 去水印计算放在独立线程里跑，界面涂抹时不会卡。
 * 只接收一块待处理区域和对应的蒙版，算完把像素传回去。
 */
import { processWatermarkRoi, processFullImageTiledWatermark } from './wm-core.js';

// 消息按 type 分两条路线：roi 处理涂出来的区域，tiled 扫整张图的平铺水印
self.onmessage = (event) => {
  const msg = event.data;
  try {
    if (msg.type === 'roi') {
      // 缓冲区是主线程移交过来的，这里就地改，算完再移交回去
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
    // 失败也带着 jobId 回一条，主线程才能把对应的等待驳回
    self.postMessage({ ok: false, jobId: msg.jobId, error: '未知的处理类型' });
  } catch (err) {
    self.postMessage({ ok: false, jobId: msg.jobId, error: (err && err.message) || String(err) });
  }
};
