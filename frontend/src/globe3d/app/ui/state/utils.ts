// Vite/Vue 适配：原文件依赖 recoil 的 AtomEffect 实现「atom ↔ StateStorage 双向同步」。
// 纯 Vue 版本改用 SyncedAtom（见 ./atoms.ts），这里只保留 StateStorage 契约本身。
export interface StateStorage {
	getStateFieldValue(key: string): any;
	setStateFieldValue(key: string, value: any): void;
	addStateFieldListener(key: string, listener: (value: any) => void): void;
	removeStateFieldListener(key: string, listener: (value: any) => void): void;
}
