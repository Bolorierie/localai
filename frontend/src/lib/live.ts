import type { LiveReply, Step, StepView, StreamEvent } from "./types";

export const emptyLive = (): LiveReply => ({ text: "", thinking: "", steps: [] });

export const stepView = (step: Step): StepView => ({
  tool_name: step.tool_name,
  arguments: step.arguments,
  status: step.ok ? "ok" : "failed",
  output: step.output,
  photos: step.photos,
});

/** Folds one streamed event into what the user sees while the reply is being written. */
export function applyStreamEvent(live: LiveReply, event: StreamEvent): LiveReply {
  switch (event.type) {
    case "delta":
      return { ...live, text: live.text + event.text };
    case "thinking":
      return { ...live, thinking: live.thinking + event.text };
    case "step_start":
      // Text written before a tool call ("Let me check…") is replaced by the step itself.
      return {
        ...live,
        text: "",
        steps: [
          ...live.steps,
          { tool_name: event.tool_name, arguments: event.arguments, status: "running", output: null, photos: [] },
        ],
      };
    case "step": {
      const steps = [...live.steps];
      let index = -1;
      for (let i = steps.length - 1; i >= 0; i--) {
        if (steps[i].status === "running") {
          index = i;
          break;
        }
      }
      const finished = stepView(event.step);
      if (index >= 0) steps[index] = finished;
      else steps.push(finished);
      return { ...live, steps };
    }
  }
}
