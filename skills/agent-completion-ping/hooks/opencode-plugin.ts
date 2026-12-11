import { Plugin } from "@opencode/plugin"
import { execFile } from "node:child_process"

const PYTHON = "__PYTHON__"
const PING = "__PING__"

export default Plugin.define({
  id: "agent-completion-ping",
  setup(ctx) {
    const controller = new AbortController()
    void (async () => {
      for await (const event of ctx.event.subscribe({
        types: ["session.idle"],
        signal: controller.signal,
      })) {
        execFile(
          PYTHON,
          [PING, "--agent", "opencode", "--event", event.type, "--dedupe-seconds", "3"],
          () => {},
        )
      }
    })()
    return () => controller.abort()
  },
})
