---
name: video-editing
description: Assemble recorded, supplied and Telos-generated video into a timed ad with Remotion or an available editor, including captions, audio and export.
---

# Assemble the approved cut

Use the host's existing editor or Remotion project. FFmpeg can trim, composite and encode existing assets. Telos is the sole generation backend. If the client cannot access a Telos media ID as a file, use an authorized export or request the clip. Keep private media inside the approved workspace. Without editing tools, return an edit plan and clearly identify unrendered work.

## Build the timeline

- Inspect source dimensions, orientation, pixel aspect, time base, audio tracks and duration with available metadata tools such as ffprobe or Mediabunny. Preserve aspect ratio. Use presentation timestamps for variable-rate captures. Set the target dimensions, fps and duration from the approved placement. Do not silently upscale a paid resolution.
- Keep the original, hook, demonstration, soundtrack and end card separately reusable. Trim dead lead-in, cut on a visible action, and preserve the response. If the result needs longer, extend a verified still. Never speed up a demonstration in a way that implies false latency.
- For Remotion, use a composition with explicit width, height, fps and durationInFrames. Convert cumulative cut times to rounded frame boundaries. At 30 fps, cuts at 0, 2, 5 and 8 seconds give sequences starting at 0, 60 and 150 lasting 60, 90 and 90 frames. Use half-open intervals. Use Sequence for local time, useCurrentFrame and useVideoConfig for deterministic animation, and clamp interpolation at both ends. Avoid wall clocks, CSS transitions and unseeded randomness. Load fonts and media before frame capture. Resolve assets with the project's supported components and staticFile for public assets. Preview exact cut frames before rendering.
- Fit recorded UI around the interaction and result. Apply the layer map from `motion-design/SKILL.md`. Keep real prices, product behavior and logo pixels independent of generated footage. Never expose unrelated tabs, customer records or tokens.

## Audio and captions

Use authorized audio. Pick one primary dialogue track, mute unwanted generated audio and lower music beneath speech. Trim fades to prevent clicks. Align taps to actions and inspect sync after every speed change. If silent playback is requested, remove audio tracks.

Transcribe the final speech. Correct names, currencies and technical terms against source audio. For Remotion captions use JSON Caption records with text, startMs, endMs, timestampMs and confidence. Preserve spaces between words and use null for unknown optional timing or confidence. Offset source cues by the clip's trim and timeline position. Group into short phrases at natural pauses. Show each cue from startMs inclusive to endMs exclusive. Prevent overlaps, orphan words and collisions with product proof. Check the full message on mute.

## Export

Render one private preview. Match the placement's current requirements. For a typical feed deliverable use H.264 MP4, yuv420p, fast start and AAC when audio is present. Verify with `video-qa/SKILL.md` before handoff. Save the final composite as its own asset, retaining the source media and control. Never count an intermediate generated plate as the completed ad.
