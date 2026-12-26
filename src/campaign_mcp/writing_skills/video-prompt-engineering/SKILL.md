---
name: video-prompt-engineering
description: Translate approved shots into model-specific Telos video jobs, validate live parameters and references, quote all costs and recover safely from an interrupted render.
---

# Write a Telos video prompt

All generated video goes through Distribution Factory's Telos media tools. This applies to text, image animation, reference shots, extensions and replacements. Never switch to another inference service, direct vendor API or local generative model. Recording real footage and editing supplied assets are separate operations. If tools or access are missing, retain the shot plan, explain what is missing and offer a Telos-enabled client or supplied footage. Never ask for secrets in chat.

## Select an operation

1. Call `list_media_models(media_type="video")` without a model. Match an explicit choice to an available ID. Otherwise start with the returned text_to_video or image_to_video recommendation, then a compatible Telos default. Confirm a substitute if the requested model is unavailable.
2. Call the same tool with that exact model. Verify the operation, required fields, enums, duration, ratio, resolution, audio, reference limits, input pointers and pricing conditions. Treat the current schema as authoritative. Omit unsupported fields. A reference image and a required first frame have different jobs.
3. Preserve the requested framing. Prepare authorized, clean references in the output ratio without stretching. Map each supported input pointer to its actual saved media ID. Do not embed tokens, private board links, customer data or unapproved assets in a prompt.

## Write one executable shot per job

Specify the first frame, subject and setting, one primary action with timing, camera path, light and palette, then the final hold. Describe what remains still and where overlay space must stay clear. Generate clean footage. Composite exact brand marks, typography, UI, numbers, disclaimers and CTA in the edit. Put technical switches in parameters. Keep exclusions short and use a separate negative prompt only if supported.

Use these writing patterns only when the selected Telos schema permits the operation.

- **Wan** — For text-led motion, describe depth layers and how the movement evolves. For a locked shot, specify the stationary horizon and final state. Check the exact ratio and resolution spelling. If available, disable prompt expansion when it would change an approved composition.
- **Seedance** — For image-led motion, assign each reference a distinct role. Describe movement relative to the source and preserve geometry. With first and last frames, describe the physical transition between them. Verify which reference combinations are legal.
- **Kling** — Separate camera travel from subject movement. Give an object a starting pose, contact point, trajectory and settled pose. If identity drifts, simplify the action before proposing a new generation.
- **Veo** — Describe a continuous shot and its sound separately. Specify cue timing and room tone for native audio when supported. For an existing soundtrack, request silent footage where possible or mute the generated track in the edit. Check duration and resolution together.
- **Other Telos models** — Use the same shot structure and the returned operation schema. Never infer feature support from a model family name.

Example prompt for an approved six-second background

> Vertical, fixed camera. Fine amber filaments along the lower edge of a charcoal field. Over four seconds a single ripple travels left to right, then settles for two seconds. Soft rim light reveals each strand. Keep the central two thirds dark and still throughout. No letters, symbols or cuts.

## Control spending and handoff

Show the model ID, scope, dimensions, billed length, references, audio choice, shot count and total currency amount. Match all pricing conditions and units, including reference or audio charges. Sum each shot and variant. If a price cannot be established, stop before submission. Obtain separate explicit approval of the estimate. Preserve a lower spending cap. If any change increases the approved total, requote before proceeding.

Use `create_media` once per approved job. Save each returned job ID and call `wait_for_media` with those IDs until finished. Poll pending IDs only. On timeout or an uncertain charge, reconcile the existing job before any new submission. If it failed, ask before paying for another attempt. Never retry by changing providers. Record returned media IDs and actual charges separately from estimates. Send the editor the chosen take, duration, timing and locked assets. Stop if only raw footage was requested.
