import type { StorageEnv } from "../storage";
import type { V21LinePushEnv } from "../v21/line-push";
export interface V213BroadcastEnv extends StorageEnv, V21LinePushEnv { V213_BROADCAST_DEDUPE?: DurableObjectNamespace; V21_SCHEDULED_PUSH_ENABLED?: string; V21_TOP20_MAX_AGE_SECONDS?: string; V213_FIELD_LOCALE?: string; V213_LINE_PRESENTATION?: string }
export type V213BroadcastSlot = "morning" | "evening" | "test";
