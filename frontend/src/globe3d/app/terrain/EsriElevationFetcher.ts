import * as Lerc from "lerc";
// Vite 适配（关键修复）：lerc 的 wasm 必须与安装的 lerc 版本严格自洽。
// 原项目把 lerc-wasm.wasm 随仓库放在 public/misc 下（对应 lerc 4.0.4，117,561 字节），
// 而 npm 的 ^4.0.4 实际会装到 4.2.0（自带 wasm 117,023 字节）：
// 用旧 wasm 配新 glue 会抛
//   LinkError: WebAssembly.instantiate(): Import #3 "a" "d": function import requires a callable
// 后果不只是地形高程失效 —— worker 生成几何前必须回主线程取高程，
// 这一步失败会让整块瓦片的 promise 失败（TileLoadingSystem → onLoad(null)），
// 表现为「3D 模式里建筑、路网全部没有」。
// 这里改为直接引用 lerc 包自带的 wasm（?url 由 Vite 输出，自动带 base 前缀），版本永远匹配。
import lercWasmUrl from "lerc/lerc-wasm.wasm?url";

export default class EsriElevationFetcher {
	private static lercLoaded: boolean = false;

	public static async fetch(x: number, y: number, zoom: number): Promise<Float32Array> {
		if (!this.lercLoaded) {
			// 见文件头说明：不使用 public/misc 下那份旧版本 wasm，避免与 lerc 版本不匹配
			await Lerc.load({ locateFile: (path, _) => lercWasmUrl });
			this.lercLoaded = true;
		}

		const nextZoom = zoom + 1;
		const outputSize = 512;
		const output = new Float32Array(outputSize * outputSize);

		const promises = [];

		for (let dx = 0; dx < 2; dx++) {
			for (let dy = 0; dy < 2; dy++) {
				const nextX = x * 2 + dx;
				const nextY = y * 2 + dy;

				const promise = this.loadAndDecodeHeight(nextX, nextY, nextZoom).then(pixelBlock => {
					const pixelOffsetX = dx * 256;
					const pixelOffsetY = dy * 256;

					for (let y = pixelOffsetY; y < pixelOffsetY + 256; y++) {
						for (let x = pixelOffsetX; x < pixelOffsetX + 256; x++) {
							const idx = (outputSize * y + x);

							const sourceX = x % 256 + 1;
							const sourceY = y % 256 + 1;

							output[idx] = pixelBlock.pixels[0][sourceY * pixelBlock.width + sourceX];
						}
					}
				}).catch(error => {
					console.error(error);
				});

				promises.push(promise);
			}
		}

		await Promise.allSettled(promises);

		return output;
	}

	private static async loadAndDecodeHeight(x: number, y: number, zoom: number): Promise<Lerc.LercData> {
		const url = `https://elevation3d.arcgis.com/arcgis/rest/services/WorldElevation3D/Terrain3D/ImageServer/tile/${zoom}/${y}/${x}`;
		const response = await fetch(url);

		if (response.status !== 200) {
			throw new Error(`Failed to load tile from ${url}`);
		}

		const arrayBuffer = await response.arrayBuffer();

		return Lerc.decode(arrayBuffer);
	}

	private static packHeightIntoRGB(height: number): [number, number, number] {
		const elevation = Math.round((height + 10000) / 0.1);

		const b = elevation % 256;
		const g = Math.floor(elevation / 256) % 256;
		const r = Math.floor(elevation / (256 * 256)) % 256;

		return [r, g, b];
	}
}