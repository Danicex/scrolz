// lib/screens/profile/settings_screen.dart
import 'package:flutter/material.dart';

import '../../core/config/demo_urls.dart';
import '../../core/theme/app_theme.dart';
import '../../core/utils/api_helper.dart';
import '../../models/user_models.dart';
import '../../widgets/api_view.dart';
import 'demo_picker_sheet.dart';

// ---------------------------------------------------------------- options
// value = enum value stored by the backend (model.py), url = demo link from env (DemoUrls).
List<DemoOption> _opts(Map<String, String> urls) => [
      for (final e in urls.entries)
        DemoOption(value: e.key, label: prettify(e.key), demoUrl: e.value),
    ];

final _voiceOptions = _opts(DemoUrls.voice); //                audio
final _bgSoundOptions = _opts(DemoUrls.bgSound); //            audio
final _fontOptions = _opts(DemoUrls.captionFont); //           img
final _colorOptions = _opts(DemoUrls.captionColor); //         img
final _templateOptions = _opts(DemoUrls.videoTemplate); //     video

const _bgPresets = [
  '#000000', '#FFFFFF', '#272831', '#0C0C0B', '#1E3A8A', '#14532D',
  '#7F1D1D', '#4C1D95', '#FED415', '#FDA014',
];

// ================================================================= screen
class SettingsScreen extends StatelessWidget {
  const SettingsScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Settings')),
      body: ApiView<UserSettings>(
        load: () =>
            ApiHelper.get<UserSettings>('/settings', parser: UserSettings.fromJson),
        // ObjectKey: a pull-to-refresh builds a new form from the fresh server data
        builder: (context, s) => _SettingsForm(key: ObjectKey(s), initial: s),
      ),
    );
  }
}

class _SettingsForm extends StatefulWidget {
  const _SettingsForm({super.key, required this.initial});

  final UserSettings initial;

  @override
  State<_SettingsForm> createState() => _SettingsFormState();
}

class _SettingsFormState extends State<_SettingsForm> {
  late UserSettings _saved = widget.initial; // what the server has
  late Map<String, dynamic> _draft = _saved.toJson(); // what the user has picked
  bool _saving = false;

  /// Only the fields the user changed.
  Map<String, dynamic> get _changes {
    final base = _saved.toJson();
    return {
      for (final e in _draft.entries)
        if (e.value != base[e.key]) e.key: e.value,
    };
  }

  String _str(String key) => _draft[key] as String;

  void _set(String key, dynamic value) => setState(() => _draft[key] = value);

  // ------------------------------------------------------------- pickers
  Future<void> _pickDemo({
    required String key,
    required String title,
    required DemoKind kind,
    required List<DemoOption> options,
  }) async {
    final v = await showDemoPicker(context,
        title: title, kind: kind, options: options, selected: _str(key));
    if (v != null) _set(key, v);
  }

  Future<void> _pickBgColor() async {
    final v = await showModalBottomSheet<String>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      backgroundColor: AppColors.surface,
      builder: (_) => _BgColorSheet(current: _str('bg_color')),
    );
    if (v != null) _set('bg_color', v);
  }

  Future<void> _pickSize() async {
    final v = await showModalBottomSheet<int>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      backgroundColor: AppColors.surface,
      builder: (_) => _SizeSheet(current: _draft['caption_size'] as int),
    );
    if (v != null) _set('caption_size', v);
  }

  // ---------------------------------------------------------------- save
  Future<void> _save() async {
    final changes = _changes;
    if (changes.isEmpty || _saving) return;
    setState(() => _saving = true);

    final res = await ApiHelper.put<UserSettings>(
      '/settings',
      body: changes, // only what changed
      context: context,
      successMessage: 'Your settings were saved.',
      parser: UserSettings.fromJson,
    );

    if (!mounted) return;
    setState(() {
      _saving = false;
      if (res.isSuccess && res.data != null) {
        _saved = res.data!;
        _draft = _saved.toJson();
      }
    });
  }

  // ------------------------------------------------------------------ UI
  @override
  Widget build(BuildContext context) {
    final dirty = _changes.isNotEmpty;

    return Column(
      children: [
        Expanded(
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 20),
            children: [
              const SectionLabel('Video'),
              InfoCard(
                child: Column(
                  children: [
                    _Row(
                      Icons.record_voice_over_outlined,
                      'Voice',
                      prettify(_str('voice')),
                      onTap: () => _pickDemo(
                          key: 'voice',
                          title: 'Choose a voice',
                          kind: DemoKind.audio,
                          options: _voiceOptions),
                    ),
                    const _Divider(),
                    _Row(
                      Icons.music_note_outlined,
                      'Background sound',
                      prettify(_str('bg_sound')),
                      onTap: () => _pickDemo(
                          key: 'bg_sound',
                          title: 'Choose a background sound',
                          kind: DemoKind.audio,
                          options: _bgSoundOptions),
                    ),
                    const _Divider(),
                    _Row(
                      Icons.palette_outlined,
                      'Background color',
                      _str('bg_color').toUpperCase(),
                      trailing: _Swatch(hex: _str('bg_color')),
                      onTap: _pickBgColor,
                    ),
                  ],
                ),
              ),
              const SectionLabel('Captions'),
              InfoCard(
                child: Column(
                  children: [
                    _Row(
                      Icons.text_fields,
                      'Font',
                      prettify(_str('caption_font')),
                      onTap: () => _pickDemo(
                          key: 'caption_font',
                          title: 'Choose a caption font',
                          kind: DemoKind.image,
                          options: _fontOptions),
                    ),
                    const _Divider(),
                    _Row(
                      Icons.format_color_text,
                      'Color',
                      prettify(_str('caption_color')),
                      onTap: () => _pickDemo(
                          key: 'caption_color',
                          title: 'Choose a caption color',
                          kind: DemoKind.image,
                          options: _colorOptions),
                    ),
                    const _Divider(),
                    _Row(
                      Icons.format_size,
                      'Size',
                      '${_draft['caption_size']} pt',
                      onTap: _pickSize,
                    ),
                  ],
                ),
              ),
              const SectionLabel('Template'),
              InfoCard(
                child: _Row(
                  Icons.dashboard_customize_outlined,
                  'Video template',
                  prettify(_str('video_template')),
                  onTap: () => _pickDemo(
                      key: 'video_template',
                      title: 'Choose a video template',
                      kind: DemoKind.video,
                      options: _templateOptions),
                ),
              ),
            ],
          ),
        ),
        // ------------------------------------------------ save button
        SafeArea(
          top: false,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 12),
            child: SizedBox(
              width: double.infinity,
              height: 54,
              child: FilledButton(
                onPressed: (dirty && !_saving) ? _save : null,
                style: FilledButton.styleFrom(
                  backgroundColor: AppColors.accent,
                  foregroundColor: Colors.black,
                  disabledBackgroundColor: AppColors.surfaceLight,
                  disabledForegroundColor: AppColors.textSecondary,
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(27)),
                  textStyle: const TextStyle(
                      fontSize: 16, fontWeight: FontWeight.w700),
                ),
                child: _saving
                    ? const SizedBox(
                        width: 22,
                        height: 22,
                        child: CircularProgressIndicator(
                            strokeWidth: 2.5, color: Colors.black),
                      )
                    : const Text('Save settings'),
              ),
            ),
          ),
        ),
      ],
    );
  }
}

// ======================================================== background color
class _BgColorSheet extends StatefulWidget {
  const _BgColorSheet({required this.current});

  final String current;

  @override
  State<_BgColorSheet> createState() => _BgColorSheetState();
}

class _BgColorSheetState extends State<_BgColorSheet> {
  late String _hex = widget.current.toUpperCase();
  late final _ctrl = TextEditingController(text: _hex);

  static final _valid = RegExp(r'^#[0-9a-fA-F]{6}$'); // same rule as the backend

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ok = _valid.hasMatch(_hex);
    return Padding(
      padding: EdgeInsets.fromLTRB(
          20, 0, 20, 16 + MediaQuery.of(context).viewInsets.bottom),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('Background color',
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
          const SizedBox(height: 16),
          Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              for (final c in _bgPresets)
                GestureDetector(
                  onTap: () => setState(() {
                    _hex = c;
                    _ctrl.text = c;
                  }),
                  child: Container(
                    width: 44,
                    height: 44,
                    decoration: BoxDecoration(
                      color: _Swatch.parse(c),
                      shape: BoxShape.circle,
                      border: Border.all(
                        color: _hex.toUpperCase() == c
                            ? AppColors.accent
                            : AppColors.divider,
                        width: _hex.toUpperCase() == c ? 3 : 1.5,
                      ),
                    ),
                  ),
                ),
            ],
          ),
          const SizedBox(height: 16),
          TextField(
            controller: _ctrl,
            textCapitalization: TextCapitalization.characters,
            maxLength: 7,
            onChanged: (v) => setState(() => _hex = v.trim()),
            decoration: InputDecoration(
              hintText: '#RRGGBB',
              counterText: '',
              errorText: ok ? null : 'Use a hex color like #FED415',
              prefixIcon: Padding(
                padding: const EdgeInsets.all(12),
                child: _Swatch(hex: ok ? _hex : '#000000'),
              ),
            ),
          ),
          const SizedBox(height: 16),
          SizedBox(
            width: double.infinity,
            height: 52,
            child: FilledButton(
              onPressed: ok
                  ? () => Navigator.of(context).pop(_hex.toUpperCase())
                  : null,
              style: FilledButton.styleFrom(
                backgroundColor: AppColors.accent,
                foregroundColor: Colors.black,
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(26)),
              ),
              child: const Text('Use this color'),
            ),
          ),
        ],
      ),
    );
  }
}

// ============================================================ caption size
class _SizeSheet extends StatefulWidget {
  const _SizeSheet({required this.current});

  final int current;

  @override
  State<_SizeSheet> createState() => _SizeSheetState();
}

class _SizeSheetState extends State<_SizeSheet> {
  late double _size = widget.current.toDouble().clamp(8, 72);

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 0, 20, 16),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('Caption size',
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
          const SizedBox(height: 16),
          Container(
            height: 110,
            width: double.infinity,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: AppColors.surfaceLight,
              borderRadius: BorderRadius.circular(18),
            ),
            // preview text is scaled down so a 72pt caption still fits the box
            child: Text('Your captions',
                style: TextStyle(
                    fontSize: _size.clamp(8, 48),
                    fontWeight: FontWeight.w700)),
          ),
          Slider(
            value: _size,
            min: 8,
            max: 72,
            divisions: 64,
            activeColor: AppColors.accent,
            label: '${_size.round()} pt',
            onChanged: (v) => setState(() => _size = v),
          ),
          Center(
            child: Text('${_size.round()} pt',
                style: const TextStyle(color: AppColors.textSecondary)),
          ),
          const SizedBox(height: 12),
          SizedBox(
            width: double.infinity,
            height: 52,
            child: FilledButton(
              onPressed: () => Navigator.of(context).pop(_size.round()),
              style: FilledButton.styleFrom(
                backgroundColor: AppColors.accent,
                foregroundColor: Colors.black,
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(26)),
              ),
              child: const Text('Use this size'),
            ),
          ),
        ],
      ),
    );
  }
}

// ================================================================ widgets
class _Row extends StatelessWidget {
  const _Row(this.icon, this.label, this.value, {this.trailing, this.onTap});

  final IconData icon;
  final String label;
  final String value;
  final Widget? trailing;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(12),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 14),
        child: Row(
          children: [
            Icon(icon, size: 22, color: AppColors.textSecondary),
            const SizedBox(width: 14),
            Expanded(
              child: Text(label,
                  style: const TextStyle(
                      fontSize: 15, fontWeight: FontWeight.w500)),
            ),
            if (trailing != null) ...[trailing!, const SizedBox(width: 8)],
            Text(value, style: const TextStyle(color: AppColors.textSecondary)),
            const SizedBox(width: 4),
            const Icon(Icons.chevron_right,
                size: 20, color: AppColors.textSecondary),
          ],
        ),
      ),
    );
  }
}

class _Swatch extends StatelessWidget {
  const _Swatch({required this.hex});

  final String hex;

  static Color parse(String hex) {
    var h = hex.replaceAll('#', '');
    if (h.length == 6) h = 'FF$h';
    return Color(int.tryParse(h, radix: 16) ?? 0xFF000000);
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 22,
      height: 22,
      decoration: BoxDecoration(
        color: parse(hex),
        shape: BoxShape.circle,
        border: Border.all(color: AppColors.divider, width: 1.5),
      ),
    );
  }
}

class _Divider extends StatelessWidget {
  const _Divider();

  @override
  Widget build(BuildContext context) =>
      Divider(height: 1, color: AppColors.divider.withValues(alpha: 0.5));
}
