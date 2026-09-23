import RenderGraph from "./RenderGraph";
import Node from "./Node";
import Pass, {InternalResourceType} from "./Pass";
import type {InternalResource, ResourcePropMap} from "./Pass";
import Resource from "./Resource";
import type PhysicalResource from "./PhysicalResource";
import PhysicalResourceBuilder from "./PhysicalResourceBuilder";
import PhysicalResourcePool from "./PhysicalResourcePool";
import type ResourceDescriptor from "./ResourceDescriptor";

// Vite 适配：PhysicalResource / ResourceDescriptor / ResourcePropMap / InternalResource
// 都是纯类型（interface），必须走 export type，否则打包器会按值导出而报 "Missing export"。
export {
	RenderGraph,
	Node,
	Pass,
	Resource,
	PhysicalResourceBuilder,
	PhysicalResourcePool,
	InternalResourceType
};

export type {
	PhysicalResource,
	ResourceDescriptor,
	ResourcePropMap,
	InternalResource
};
