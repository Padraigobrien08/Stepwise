export type StepResult = {
  step_number: number;
  step_id: string;
  tutorial_id: string;
  tutorial_title?: string;
  source_url?: string;
  source_type?: string;
  video_id?: string;
  // Every step of the tutorial; length is its last step's end time (null without video).
  tutorial_step_count?: number;
  tutorial_length_s?: number | null;
  timestamp_start: number | null;
  timestamp_end: number | null;
  visual_reference: string | null;
  text: string;
  title: string | null;
  description: string | null;
};

export type Message = {
  id: string;
  role: "user" | "assistant";
  text?: string;
  scopedTitle?: string;
  result?: { answer: string; steps: StepResult[] };
  error?: string;
  loading?: boolean;
  answerStreaming?: boolean;
};

export type Tutorial = { id: string; title: string; step_count: number };

export type Scope = { id: string; title: string } | null;
