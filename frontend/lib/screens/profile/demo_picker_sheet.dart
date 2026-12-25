// lib/screens/profile/demo_picker_sheet.dart
//
// Bottom sheet that lists the options of one setting and renders each option's demo:
//   DemoKind.audio  -> plays the url when the option is tapped  (voice, background sound)
//   DemoKind.image  -> shows the picture                        (caption font / color)
//   DemoKind.video  -> plays the clip, looping                  (video template)
// Returns the chosen option value (e.g. "voice_2") or null when dismissed.
import 'package:flutter/material.dart';
import 'package:just_audio/just_audio.dart';
import 'package:video_player/video_player.dart';

import '../../core/theme/app_theme.dart';

enum DemoKind { audio, image, video }

class DemoOption {
  const DemoOption({required this.value, required this.label, required this.demoUrl});

  final String value; // what the backend stores, e.g. "voice_2"
  final String label; // what the user sees, e.g. "Voice 2"
  final String demoUrl; // from env (DemoUrls); may be empty
}

Future<String?> showDemoPicker(
  BuildContext context, {
  required String title,
  required DemoKind kind,
  required List<DemoOption> options,
  required String selected,
}) {
  return showModalBottomSheet<String>(
    context: context,
    isScrollControlled: true,
    backgroundColor: AppColors.surface,
    showDragHandle: true,
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
    ),
    builder: (_) => _DemoPickerSheet(
      title: title,
      kind: kind,
      options: options,
      selected: selected,
    ),
  );
}

class _DemoPickerSheet extends StatefulWidget {
  const _DemoPickerSheet({
    required this.title,
    required this.kind,
    required this.options,
    required this.selected,
  });

  final String title;
  final DemoKind kind;
  final List<DemoOption> options;
  final String selected;

  @override
  State<_DemoPickerSheet> createState() => _DemoPickerSheetState();
}

class _DemoPickerSheetState extends State<_DemoPickerSheet> {
  late String _selected = widget.selected;

  AudioPlayer? _audio;
  VideoPlayerController? _video;
  int _gen = 0; // bumped on every tap so a slow, older load cannot overwrite a newer one
  bool _loading = false;
  bool _playing = false;
  String? _error;

  DemoOption get _current => widget.options.firstWhere(
        (o) => o.value == _selected,
        orElse: () => widget.options.first,
      );

  @override
  void initState() {
    super.initState();
    if (widget.kind == DemoKind.audio) {
      _audio = AudioPlayer();
      _audio!.playerStateStream.listen((s) {
        if (!mounted) return;
        final playing =
            s.playing && s.processingState != ProcessingState.completed;
        if (playing != _playing) setState(() => _playing = playing);
      });
    }
  }

  @override
  void dispose() {
    _gen++;
    _audio?.dispose();
    _video?.dispose();
    super.dispose();
  }

  // ------------------------------------------------------------ selecting
  void _select(DemoOption o) {
    setState(() => _selected = o.value);
    switch (widget.kind) {
      case DemoKind.audio:
        _playAudio(o.demoUrl);
      case DemoKind.video:
        _playVideo(o.demoUrl);
      case DemoKind.image:
        setState(() => _error = null);
    }
  }

  Future<void> _playAudio(String url) async {
    final gen = ++_gen;
    final player = _audio!;
    if (url.isEmpty) {
      setState(() {
        _loading = false;
        _error = 'No demo available for this option.';
      });
      return;
    }
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      await player.stop();
      await player.setUrl(url);
      if (gen != _gen || !mounted) return;
      setState(() => _loading = false);
      await player.play(); // completes when the demo ends
    } catch (_) {
      if (gen != _gen || !mounted) return;
      setState(() {
        _loading = false;
        _error = 'Could not play this demo.';
      });
    }
  }

  Future<void> _playVideo(String url) async {
    final gen = ++_gen;
    final old = _video;
    setState(() {
      _video = null; // detach from the widget tree first...
      _loading = url.isNotEmpty;
      _error = url.isEmpty ? 'No demo available for this option.' : null;
    });
    // ...then dispose after the frame, so the VideoPlayer widget never sees a dead controller
    WidgetsBinding.instance.addPostFrameCallback((_) => old?.dispose());
    if (url.isEmpty) return;

    final c = VideoPlayerController.networkUrl(Uri.parse(url));
    try {
      await c.initialize();
      if (gen != _gen || !mounted) {
        c.dispose();
        return;
      }
      await c.setLooping(true);
      await c.play();
      setState(() {
        _video = c;
        _loading = false;
      });
    } catch (_) {
      c.dispose();
      if (gen != _gen || !mounted) return;
      setState(() {
        _loading = false;
        _error = 'Could not play this demo.';
      });
    }
  }

  Future<void> _togglePlay() async {
    if (widget.kind == DemoKind.audio) {
      if (_playing) {
        await _audio!.pause();
      } else if (_audio!.processingState == ProcessingState.idle) {
        await _playAudio(_current.demoUrl);
      } else {
        if (_audio!.processingState == ProcessingState.completed) {
          await _audio!.seek(Duration.zero);
        }
        _audio!.play();
      }
    } else if (widget.kind == DemoKind.video) {
      final c = _video;
      if (c == null) {
        await _playVideo(_current.demoUrl);
      } else if (c.value.isPlaying) {
        await c.pause();
        if (mounted) setState(() {});
      } else {
        await c.play();
        if (mounted) setState(() {});
      }
    }
  }

  // ------------------------------------------------------------------- UI
  @override
  Widget build(BuildContext context) {
    final maxH = MediaQuery.of(context).size.height * 0.85;
    return ConstrainedBox(
      constraints: BoxConstraints(maxHeight: maxH),
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 16),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(widget.title,
                  style: const TextStyle(
                      fontSize: 20, fontWeight: FontWeight.w700)),
              const SizedBox(height: 14),
              _preview(),
              const SizedBox(height: 14),
              Flexible(
                child: SingleChildScrollView(
                  child: widget.kind == DemoKind.image
                      ? _imageGrid()
                      : _optionList(),
                ),
              ),
              const SizedBox(height: 14),
              SizedBox(
                width: double.infinity,
                height: 52,
                child: FilledButton(
                  onPressed: () => Navigator.of(context).pop(_selected),
                  style: FilledButton.styleFrom(
                    backgroundColor: AppColors.accent,
                    foregroundColor: Colors.black,
                    shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(26)),
                    textStyle: const TextStyle(
                        fontSize: 16, fontWeight: FontWeight.w700),
                  ),
                  child: Text('Use ${_current.label}'),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _preview() {
    final Widget child;
    switch (widget.kind) {
      case DemoKind.image:
        child = _networkImage(_current.demoUrl, BoxFit.contain);
      case DemoKind.audio:
        child = _audioPreview();
      case DemoKind.video:
        child = _videoPreview();
    }
    return Container(
      height: 200,
      width: double.infinity,
      clipBehavior: Clip.antiAlias,
      decoration: BoxDecoration(
        color: AppColors.surfaceLight,
        borderRadius: BorderRadius.circular(18),
      ),
      child: child,
    );
  }

  Widget _audioPreview() {
    return Column(
      mainAxisAlignment: MainAxisAlignment.center,
      children: [
        if (_loading)
          const SizedBox(
            width: 56,
            height: 56,
            child: Padding(
              padding: EdgeInsets.all(14),
              child: CircularProgressIndicator(
                  strokeWidth: 3, color: AppColors.accent),
            ),
          )
        else
          IconButton.filled(
            iconSize: 32,
            style: IconButton.styleFrom(
              backgroundColor: AppColors.accent,
              foregroundColor: Colors.black,
              fixedSize: const Size(56, 56),
            ),
            onPressed: _togglePlay,
            icon: Icon(_playing ? Icons.pause : Icons.play_arrow),
          ),
        const SizedBox(height: 12),
        Text(_current.label,
            style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
        const SizedBox(height: 4),
        Text(
          _error ?? (_playing ? 'Playing demo…' : 'Tap an option to hear it'),
          style: TextStyle(
              color: _error != null ? AppColors.accent : AppColors.textSecondary,
              fontSize: 13),
        ),
      ],
    );
  }

  Widget _videoPreview() {
    final c = _video;
    if (_loading) {
      return const Center(
          child: CircularProgressIndicator(color: AppColors.accent));
    }
    if (c == null) {
      return Center(
        child: Text(
          _error ?? 'Tap an option to watch its demo',
          style: TextStyle(
              color: _error != null ? AppColors.accent : AppColors.textSecondary),
        ),
      );
    }
    return GestureDetector(
      onTap: _togglePlay,
      child: Stack(
        alignment: Alignment.center,
        children: [
          FittedBox(
            fit: BoxFit.contain,
            child: SizedBox(
              width: c.value.size.width,
              height: c.value.size.height,
              child: VideoPlayer(c),
            ),
          ),
          if (!c.value.isPlaying)
            const Icon(Icons.play_circle_fill,
                size: 56, color: AppColors.accent),
        ],
      ),
    );
  }

  Widget _networkImage(String url, BoxFit fit) {
    if (url.isEmpty) {
      return const Center(
        child: Text('No demo available',
            style: TextStyle(color: AppColors.textSecondary)),
      );
    }
    return Image.network(
      url,
      fit: fit,
      loadingBuilder: (_, child, progress) => progress == null
          ? child
          : const Center(
              child: CircularProgressIndicator(color: AppColors.accent)),
      errorBuilder: (_, __, ___) => const Center(
        child: Icon(Icons.broken_image_outlined,
            color: AppColors.textSecondary, size: 32),
      ),
    );
  }

  // ---------------------------------------------------------- option lists
  Widget _optionList() {
    return Column(
      children: [
        for (final o in widget.options)
          _OptionTile(
            label: o.label,
            selected: o.value == _selected,
            leading: widget.kind == DemoKind.audio
                ? (o.value == _selected && _playing
                    ? Icons.graphic_eq
                    : Icons.volume_up_outlined)
                : Icons.movie_outlined,
            onTap: () => _select(o),
          ),
      ],
    );
  }

  Widget _imageGrid() {
    return GridView.count(
      crossAxisCount: 3,
      shrinkWrap: true,
      physics: const NeverScrollableScrollPhysics(),
      mainAxisSpacing: 10,
      crossAxisSpacing: 10,
      childAspectRatio: 1,
      children: [
        for (final o in widget.options)
          GestureDetector(
            onTap: () => _select(o),
            child: Container(
              clipBehavior: Clip.antiAlias,
              decoration: BoxDecoration(
                color: AppColors.surfaceLight,
                borderRadius: BorderRadius.circular(14),
                border: Border.all(
                  color: o.value == _selected
                      ? AppColors.accent
                      : Colors.transparent,
                  width: 2,
                ),
              ),
              child: Stack(
                fit: StackFit.expand,
                children: [
                  _networkImage(o.demoUrl, BoxFit.cover),
                  Positioned(
                    left: 0,
                    right: 0,
                    bottom: 0,
                    child: Container(
                      color: Colors.black54,
                      padding: const EdgeInsets.symmetric(vertical: 3),
                      child: Text(o.label,
                          textAlign: TextAlign.center,
                          style: const TextStyle(fontSize: 11)),
                    ),
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

class _OptionTile extends StatelessWidget {
  const _OptionTile({
    required this.label,
    required this.selected,
    required this.leading,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final IconData leading;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Material(
        color: selected ? AppColors.accentDim : AppColors.surfaceLight,
        borderRadius: BorderRadius.circular(14),
        child: InkWell(
          borderRadius: BorderRadius.circular(14),
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
            child: Row(
              children: [
                Icon(leading,
                    size: 22,
                    color: selected ? AppColors.accent : AppColors.textSecondary),
                const SizedBox(width: 14),
                Expanded(
                  child: Text(label,
                      style: const TextStyle(
                          fontSize: 15, fontWeight: FontWeight.w500)),
                ),
                if (selected)
                  const Icon(Icons.check_circle,
                      size: 22, color: AppColors.accent),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
