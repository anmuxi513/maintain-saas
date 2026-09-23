import type OverlayPass from "~/app/render/passes/OverlayPass";

/**
 * 叠加通道登记处：让引擎外部（Vue 前端 / bridge）能拿到当前生效的 OverlayPass 实例。
 *
 * 为什么不从系统管理器里取：PassManager / RenderSystem 没有对外暴露 pass 查询接口，
 * 走"pass 自己在构造时登记"这种方式改动最小、也不需要在引擎里加公开 API。
 * 与 `app/ui/vueUIRegistry.ts` 是同一套做法。
 */
let activePass: OverlayPass | null = null;

export const setActiveOverlayPass = (pass: OverlayPass | null): void => {
	activePass = pass;
};

export const getActiveOverlayPass = (): OverlayPass | null => activePass;
