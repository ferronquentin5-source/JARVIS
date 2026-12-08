# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## User and purpose

JARVIS is a personal assistant for conversational requests and selected computer tasks. The owner wants a minimal, black interface with a particle bubble inspired by the supplied reference, plus typing and a reliable microphone flow.

## Product direction

The whole window is the animated bubble on pure black. No text field, buttons, panels or navigation. The latest exchange appears as a faint caption below the bubble and fades away. Typing is still possible without any box: text shows under the bubble, Enter sends it.

## Voice conversation

Clicking the bubble (or pressing Space) starts a hands-free conversation: JARVIS listens, answers aloud, then listens again, until the user clicks again, presses Escape, or says goodbye. Clicking while JARVIS speaks interrupts him. The microphone only opens after that explicit click, shows its state through the bubble and the window title, and closes itself after about 75 seconds without speech. Captured speech goes to Groq for transcription; reply text goes to Microsoft for Edge speech.

## Safety and continuity

Keep explicit approval dialogs for actions that modify the computer. Existing local memory, reminder, PIN, and encrypted key storage remain available. The terminal interface continues to provide advanced settings.
