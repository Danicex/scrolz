// lib/core/config/demo_urls.dart
//
// Demo links come from env, never hard-coded. Run / build with:
//   flutter run --dart-define-from-file=env.json
//   flutter build apk --dart-define-from-file=env.json
//
// frontend/env.json  (already in .gitignore):
// {
//   "API_BASE_URL": "http://10.0.2.2:8000",
//   "DEMO_VOICE_1": "https://.../voice_1.mp3",          ... DEMO_VOICE_5
//   "DEMO_BG_SOUND_1": "https://.../sound_1.mp3",       ... DEMO_BG_SOUND_5
//   "DEMO_CAPTION_FONT_1": "https://.../font_1.png",    ... DEMO_CAPTION_FONT_5
//   "DEMO_CAPTION_COLOR_1": "https://.../color_1.png",  ... DEMO_CAPTION_COLOR_7
//   "DEMO_TEMPLATE_1": "https://.../tmplt_1.mp4",       ... DEMO_TEMPLATE_3
// }
//
// String.fromEnvironment only works with literal keys, so every key is written out.
// Map keys are the exact enum values the backend stores (model.py).
abstract class DemoUrls {
  // ---- audio
  static const Map<String, String> voice = {
    'voice_1': String.fromEnvironment('DEMO_VOICE_1'),
    'voice_2': String.fromEnvironment('DEMO_VOICE_2'),
    'voice_3': String.fromEnvironment('DEMO_VOICE_3'),
    'voice_4': String.fromEnvironment('DEMO_VOICE_4'),
    'voice_5': String.fromEnvironment('DEMO_VOICE_5'),
  };

  static const Map<String, String> bgSound = {
    'sound_1': String.fromEnvironment('DEMO_BG_SOUND_1'),
    'sound_2': String.fromEnvironment('DEMO_BG_SOUND_2'),
    'sound_3': String.fromEnvironment('DEMO_BG_SOUND_3'),
    'sound_4': String.fromEnvironment('DEMO_BG_SOUND_4'),
    'sound_5': String.fromEnvironment('DEMO_BG_SOUND_5'),
  };

  // ---- image
  static const Map<String, String> captionFont = {
    'font_1': String.fromEnvironment('DEMO_CAPTION_FONT_1'),
    'font_2': String.fromEnvironment('DEMO_CAPTION_FONT_2'),
    'font_3': String.fromEnvironment('DEMO_CAPTION_FONT_3'),
    'font_4': String.fromEnvironment('DEMO_CAPTION_FONT_4'),
    'font_5': String.fromEnvironment('DEMO_CAPTION_FONT_5'),
  };

  static const Map<String, String> captionColor = {
    'color_1': String.fromEnvironment('DEMO_CAPTION_COLOR_1'),
    'color_2': String.fromEnvironment('DEMO_CAPTION_COLOR_2'),
    'color_3': String.fromEnvironment('DEMO_CAPTION_COLOR_3'),
    'color_4': String.fromEnvironment('DEMO_CAPTION_COLOR_4'),
    'color_5': String.fromEnvironment('DEMO_CAPTION_COLOR_5'),
    'color_6': String.fromEnvironment('DEMO_CAPTION_COLOR_6'),
    'color_7': String.fromEnvironment('DEMO_CAPTION_COLOR_7'),
  };

  // ---- video
  static const Map<String, String> videoTemplate = {
    'video_tmplt_1': String.fromEnvironment('DEMO_TEMPLATE_1'),
    'video_tmplt_2': String.fromEnvironment('DEMO_TEMPLATE_2'),
    'video_tmplt_3': String.fromEnvironment('DEMO_TEMPLATE_3'),
  };
}
