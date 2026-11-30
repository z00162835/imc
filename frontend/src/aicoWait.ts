/** 等待回答已经过去的整秒。不足 1 秒是 0（SPEC 第 9.4 节）。 */
export function waitSeconds(elapsedMs: number): number {
  if (elapsedMs < 0) return 0
  return Math.floor(elapsedMs / 1000)
}
