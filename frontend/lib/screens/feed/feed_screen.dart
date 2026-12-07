// lib/screens/feed/feed_screen.dart
//
// Reels-style vertical video feed.
//  - FeedScreen()                              -> loads videos from GET /feed/shuffle, 10 at a time
//  - FeedScreen(items: [...], asPage: true)    -> shows the videos you pass in

import 'package:flutter/material.dart';
import 'package:video_player/video_player.dart';

import '../../core/theme/app_theme.dart';
import '../../core/utils/api_helper.dart';
import '../../models/library_models.dart';

class FeedItem {
  const FeedItem({
    required this.title,
    required this.videoUrl,
    this.userName = '',
    this.thumbnail,
  });

  final String title;
  final String videoUrl;
  final String userName;
  final String? thumbnail;

  factory FeedItem.fromJson(Map<String, dynamic> j) => FeedItem(
        title: (j['title'] ?? '').toString(),
        videoUrl: mediaUrl(j['video_url'] as String?) ?? '',
        userName: (j['user_name'] ?? '').toString(),
        // the API spells it "thumnail"; the correct spelling is accepted too
        thumbnail: mediaUrl((j['thumnail'] ?? j['thumbnail']) as String?),
      );
}

/// Mute is shared by every reel, like on Instagram.
final ValueNotifier<bool> _muted = ValueNotifier(false);

class FeedScreen extends StatefulWidget {
  const FeedScreen({
    super.key,
    this.items,
    this.initialIndex = 0,
    this.asPage = false,
    this.active = true,
  });

  /// Videos to show. null = load them from GET /feed/shuffle.
  final List<FeedItem>? items;
  final int initialIndex;

  /// true when opened with Navigator.push: black page with a back button.
  final bool asPage;

  /// false while another tab is showing (the dashboard keeps every tab alive).
  final bool active;

  @override
  State<FeedScreen> createState() => _FeedScreenState();
}

class _FeedScreenState extends State<FeedScreen> {
  late final PageController _pages;
  List<FeedItem> _items = const [];
  bool _loading = false;
  bool _loaded = false;
  String? _error;
  int _current = 0;
  bool _fetchingMore = false;

  @override
  void initState() {
    super.initState();
    final given = widget.items;
    if (given != null) {
      _items = given;
      _loaded = true;
      _current = given.isEmpty ? 0 : widget.initialIndex.clamp(0, given.length - 1);
    } else if (widget.active) {
      _load();
    }
    _pages = PageController(initialPage: _current);
  }

  @override
  void didUpdateWidget(FeedScreen old) {
    super.didUpdateWidget(old);
    // a tab loads its videos the first time it is shown
    if (widget.active && !_loaded && !_loading && widget.items == null) _load();
  }

  @override
  void dispose() {
    _pages.dispose();
    super.dispose();
  }

  Future<ApiResult<List<FeedItem>>> _fetch() => ApiHelper.get<List<FeedItem>>(
        '/feed/shuffle',
        showError: false,
        parser: (json) => extractList(json)
            .map((e) => FeedItem.fromJson(Map<String, dynamic>.from(e as Map)))
            .where((i) => i.videoUrl.isNotEmpty)
            .toList(),
      );

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final res = await _fetch();
    if (!mounted) return;
    setState(() {
      _loading = false;
      if (res.isSuccess) {
        _items = res.data ?? [];
        _loaded = true;
      } else {
        _error = res.error;
      }
    });
  }

  Future<void> _loadMore() async {
    if (widget.items != null || _fetchingMore) return;
    _fetchingMore = true;
    final res = await _fetch();
    _fetchingMore = false;
    if (mounted) setState(() => _items = [..._items, ...?res.data]);
  }

  @override
  Widget build(BuildContext context) {
    final body = _body();
    if (!widget.asPage) return ColoredBox(color: Colors.black, child: body);

    return Scaffold(
      backgroundColor: Colors.black,
      body: Stack(
        children: [
          Positioned.fill(child: body),
          SafeArea(
            child: Align(
              alignment: Alignment.topLeft,
              child: IconButton(
                onPressed: () => Navigator.of(context).pop(),
                icon: const Icon(
                  Icons.arrow_back,
                  color: Colors.white,
                  shadows: [Shadow(blurRadius: 8, color: Colors.black54)],
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _body() {
    if (_error != null) {
      return _Message(text: _error!, action: 'Retry', onTap: _load);
    }
    if (_loading || !_loaded) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_items.isEmpty) return const _Message(text: 'No videos yet.');

    return PageView.builder(
      controller: _pages,
      scrollDirection: Axis.vertical,
      allowImplicitScrolling: true, // the next video is prepared before you swipe
      itemCount: _items.length,
      onPageChanged: (i) {
        setState(() => _current = i);
        if (i >= _items.length - 3) _loadMore(); // fetch before they run out
      },
      itemBuilder: (_, i) => _ReelPage(
        key: ValueKey('${_items[i].videoUrl}#$i'),
        item: _items[i],
        active: widget.active && i == _current,
      ),
    );
  }
}

class _Message extends StatelessWidget {
  const _Message({required this.text, this.action, this.onTap});

  final String text;
  final String? action;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(text,
              textAlign: TextAlign.center,
              style: const TextStyle(color: AppColors.textSecondary)),
          if (action != null) ...[
            const SizedBox(height: 12),
            FilledButton(onPressed: onTap, child: Text(action!)),
          ],
        ],
      ),
    );
  }
}

// ============================================================ one reel
class _ReelPage extends StatefulWidget {
  const _ReelPage({super.key, required this.item, required this.active});

  final FeedItem item;
  final bool active;

  @override
  State<_ReelPage> createState() => _ReelPageState();
}

class _ReelPageState extends State<_ReelPage> {
  late final VideoPlayerController _ctrl;
  bool _ready = false;
  bool _failed = false;
  bool _paused = false;
  bool _liked = false;
  bool _heart = false;

  @override
  void initState() {
    super.initState();
    _ctrl = VideoPlayerController.networkUrl(Uri.parse(widget.item.videoUrl));
    _muted.addListener(_applyVolume);
    _init();
  }

  Future<void> _init() async {
    try {
      await _ctrl.initialize();
      await _ctrl.setLooping(true);
      await _ctrl.setVolume(_muted.value ? 0 : 1);
      if (!mounted) return;
      setState(() => _ready = true);
      if (widget.active) _ctrl.play();
    } catch (_) {
      if (mounted) setState(() => _failed = true);
    }
  }

  void _applyVolume() {
    if (_ready) _ctrl.setVolume(_muted.value ? 0 : 1);
  }

  @override
  void didUpdateWidget(_ReelPage old) {
    super.didUpdateWidget(old);
    if (!_ready) return;
    if (widget.active && !old.active) {
      _paused = false;
      _ctrl.play();
    } else if (!widget.active && old.active) {
      _ctrl.pause();
      _ctrl.seekTo(Duration.zero); // coming back starts the video again
    }
  }

  @override
  void dispose() {
    _muted.removeListener(_applyVolume);
    _ctrl.dispose();
    super.dispose();
  }

  void _toggle() {
    if (!_ready) return;
    setState(() {
      if (_ctrl.value.isPlaying) {
        _ctrl.pause();
        _paused = true;
      } else {
        _ctrl.play();
        _paused = false;
      }
    });
  }

  void _like() {
    setState(() {
      _liked = true;
      _heart = true;
    });
    Future.delayed(const Duration(milliseconds: 700), () {
      if (mounted) setState(() => _heart = false);
    });
  }

  void _soon() {
    ScaffoldMessenger.of(context)
        .showSnackBar(const SnackBar(content: Text('Coming soon')));
  }

  @override
  Widget build(BuildContext context) {
    final item = widget.item;
    final safeBottom = MediaQuery.of(context).padding.bottom;
    final name = item.userName.isEmpty ? 'scrolz' : item.userName;

    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: _toggle,
      onDoubleTap: _like,
      child: Stack(
        fit: StackFit.expand,
        children: [
          const ColoredBox(color: Colors.black),

          // video (fills the screen, edges cropped like Reels)
          if (_ready)
            FittedBox(
              fit: BoxFit.cover,
              clipBehavior: Clip.hardEdge,
              child: SizedBox(
                width: _ctrl.value.size.width,
                height: _ctrl.value.size.height,
                child: VideoPlayer(_ctrl),
              ),
            )
          else if (item.thumbnail != null)
            Image.network(
              item.thumbnail!,
              fit: BoxFit.cover,
              errorBuilder: (_, __, ___) => const SizedBox.shrink(),
            ),

          if (!_ready && !_failed)
            const Center(child: CircularProgressIndicator(color: Colors.white)),
          if (_failed)
            const Center(
              child: Text('Could not load this video',
                  style: TextStyle(color: Colors.white70)),
            ),

          // dark fade behind the text
          const Positioned(
            left: 0,
            right: 0,
            bottom: 0,
            height: 280,
            child: IgnorePointer(
              child: DecoratedBox(
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    colors: [Colors.transparent, Colors.black87],
                  ),
                ),
              ),
            ),
          ),

          if (_paused)
            const IgnorePointer(
              child: Center(
                child: Icon(Icons.play_arrow_rounded,
                    size: 84, color: Colors.white70),
              ),
            ),
          IgnorePointer(
            child: Center(
              child: AnimatedOpacity(
                opacity: _heart ? 1 : 0,
                duration: const Duration(milliseconds: 200),
                child: const Icon(Icons.favorite, size: 96, color: Colors.white),
              ),
            ),
          ),

          // user + caption
          Positioned(
            left: 14,
            right: 84,
            bottom: 26 + safeBottom,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    CircleAvatar(
                      radius: 16,
                      backgroundColor: AppColors.accent,
                      child: Text(
                        name.characters.first.toUpperCase(),
                        style: const TextStyle(
                            color: Colors.black, fontWeight: FontWeight.w800),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Flexible(
                      child: Text(
                        name,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                            color: Colors.white,
                            fontWeight: FontWeight.w700,
                            fontSize: 15),
                      ),
                    ),
                  ],
                ),
                if (item.title.isNotEmpty) ...[
                  const SizedBox(height: 10),
                  Text(
                    item.title,
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(color: Colors.white, fontSize: 14),
                  ),
                ],
              ],
            ),
          ),

          // action buttons on the right
          Positioned(
            right: 8,
            bottom: 40 + safeBottom,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                _Action(
                  icon: _liked ? Icons.favorite : Icons.favorite_border,
                  color: _liked ? Colors.redAccent : Colors.white,
                  onTap: () => setState(() => _liked = !_liked),
                ),
                _Action(icon: Icons.mode_comment_outlined, onTap: _soon),
                _Action(icon: Icons.send_outlined, onTap: _soon),
                ValueListenableBuilder<bool>(
                  valueListenable: _muted,
                  builder: (_, muted, __) => _Action(
                    icon: muted ? Icons.volume_off : Icons.volume_up,
                    onTap: () => _muted.value = !muted,
                  ),
                ),
              ],
            ),
          ),

          // thin progress bar along the bottom (drag to scrub)
          if (_ready)
            Positioned(
              left: 0,
              right: 0,
              bottom: 0,
              child: VideoProgressIndicator(
                _ctrl,
                allowScrubbing: true,
                padding: EdgeInsets.zero,
                colors: const VideoProgressColors(
                  playedColor: Colors.white,
                  bufferedColor: Colors.white24,
                  backgroundColor: Colors.white12,
                ),
              ),
            ),
        ],
      ),
    );
  }
}

class _Action extends StatelessWidget {
  const _Action({required this.icon, required this.onTap, this.color = Colors.white});

  final IconData icon;
  final VoidCallback onTap;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 4),
        child: Icon(
          icon,
          color: color,
          size: 30,
          shadows: const [Shadow(blurRadius: 8, color: Colors.black54)],
        ),
      ),
    );
  }
}