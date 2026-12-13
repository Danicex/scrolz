import 'package:flutter/material.dart';
import '../../core/theme/app_theme.dart';
import '../../models/chat_models.dart';
import 'chat_controller.dart';
import '../../models/library_models.dart';

class ChatScreen extends StatefulWidget {
  const ChatScreen({
    super.key,
    this.controller,
    this.asPage = false,
    this.projectId,
    this.chunkId,
    this.contextLabel,
    this.contextText,
  });

  /// Chat tab: DashboardScreen owns the controller so the side drawer can share it.
  /// Leave null for the reader's "Ask AI" page; it then makes its own.
  final ChatController? controller;

  /// true when pushed from the reader (adds a Scaffold + back button).
  /// false when used as a tab body, exactly as before.
  final bool asPage;

  /// Page the user was reading when they tapped "Ask AI".
  final int? projectId;
  final int? chunkId;
  final String? contextLabel;
  final String? contextText;

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  late final ChatController _c;
  late final bool _ownsController;

  final _controller = TextEditingController();
  final _scroll = ScrollController();
  int _lastCount = 0;
  bool _lastSending = false;

  bool get _hasContext => (widget.contextText ?? '').trim().isNotEmpty;

  @override
  void initState() {
    super.initState();
    _ownsController = widget.controller == null;
    _c = widget.controller ??
        ChatController(
          projectId: widget.projectId,
          chunkId: widget.chunkId,
          contextText: widget.contextText,
        );
    _c.addListener(_onChanged);
    if (_ownsController) _c.ensureLoaded(); // the tab's controller loads when the tab opens
  }

  @override
  void dispose() {
    _c.removeListener(_onChanged);
    if (_ownsController) _c.dispose();
    _controller.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _onChanged() {
    if (_c.messages.length != _lastCount || _c.sending != _lastSending) {
      _lastCount = _c.messages.length;
      _lastSending = _c.sending;
      _scrollToEnd();
    }
  }

  void _send() {
    final text = _controller.text.trim();
    if (text.isEmpty || _c.sending || _c.loadingChat) return;
    _controller.clear();
    _c.send(text);
  }

  void _scrollToEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scroll.hasClients) return;
      _scroll.animateTo(
        _scroll.position.maxScrollExtent,
        duration: const Duration(milliseconds: 250),
        curve: Curves.easeOut,
      );
    });
  }

  // ----------------------------------------------------------------- build
  @override
  Widget build(BuildContext context) {
    final body = AnimatedBuilder(
      animation: _c,
      builder: (context, _) => Column(
        children: [
          if (_hasContext) _contextBanner(),
          Expanded(
            child: _c.loadingChat
                ? const Center(child: CircularProgressIndicator())
                : _c.messages.isEmpty
                    ? _emptyState()
                    : _messageList(),
          ),
          _inputBar(),
          const SizedBox(height: 12),
        ],
      ),
    );

    if (!widget.asPage) return body;

    return Scaffold(
      appBar: AppBar(title: const Text('Ask AI')),
      body: SafeArea(child: body),
    );
  }

  /// Replaces the old Instant / Expert / Vision tabs.
  Widget _emptyState() {
    final name = _c.username;
    return ListView(
      padding: const EdgeInsets.symmetric(horizontal: 24),
      children: [
        SizedBox(height: widget.asPage ? 60 : 120),
        Center(
          child: Container(
            width: 64,
            height: 64,
            decoration: const BoxDecoration(
              color: AppColors.accentDim,
              shape: BoxShape.circle,
            ),
            child: const Icon(Icons.auto_awesome_rounded,
                color: AppColors.accent, size: 30),
          ),
        ),
        const SizedBox(height: 22),
        Center(
          child: Text(
            name == null ? 'Hello 👋' : 'Hello, $name 👋',
            textAlign: TextAlign.center,
            style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w700),
          ),
        ),
        const SizedBox(height: 10),
        const Center(
          child: Text(
            'What would you like to learn today?',
            textAlign: TextAlign.center,
            style: TextStyle(color: AppColors.textSecondary, fontSize: 15),
          ),
        ),
      ],
    );
  }

  Widget _messageList() {
    final messages = _c.messages;
    return ListView.builder(
      controller: _scroll,
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
      itemCount: messages.length + (_c.sending ? 1 : 0),
      itemBuilder: (_, i) {
        if (i >= messages.length) return _typingBubble();
        return _bubble(messages[i]);
      },
    );
  }

  Widget _bubble(ChatMsg m) {
    final isUser = m.role == ChatRole.user;
    final bg = m.isError
        ? Colors.redAccent.withOpacity(0.15)
        : isUser
            ? AppColors.accentDim
            : AppColors.surface;

    return Align(
      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        constraints: BoxConstraints(
          maxWidth: MediaQuery.of(context).size.width * 0.8,
        ),
        decoration: BoxDecoration(
          color: bg,
          borderRadius: BorderRadius.only(
            topLeft: const Radius.circular(18),
            topRight: const Radius.circular(18),
            bottomLeft: Radius.circular(isUser ? 18 : 4),
            bottomRight: Radius.circular(isUser ? 4 : 18),
          ),
        ),
        child: SelectableText(m.text, style: const TextStyle(height: 1.4)),
      ),
    );
  }

  Widget _typingBubble() {
    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        decoration: BoxDecoration(
          color: AppColors.surface,
          borderRadius: BorderRadius.circular(18),
        ),
        child: const SizedBox(
          width: 18,
          height: 18,
          child: CircularProgressIndicator(strokeWidth: 2),
        ),
      ),
    );
  }

  Widget _contextBanner() {
    final label = widget.contextLabel ?? 'this page';
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.fromLTRB(12, 4, 12, 8),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: AppColors.accentDim,
        borderRadius: BorderRadius.circular(14),
      ),
      child: Row(
        children: [
          const Icon(Icons.menu_book_outlined,
              size: 18, color: AppColors.accent),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              'Asking about $label',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(
                  color: AppColors.accent, fontWeight: FontWeight.w600),
            ),
          ),
        ],
      ),
    );
  }

  // -------------------------------------------------------------- input bar
    // -------------------------------------------------------------- input bar
  Widget _inputBar() {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 12),
      child: Container(
        padding: const EdgeInsets.fromLTRB(16, 8, 6, 6),
        decoration: BoxDecoration(
          color: AppColors.surface,
          borderRadius: BorderRadius.circular(24),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // the reader is locked to its own project, so only the chat tab gets the picker
            if (!_c.locked) _projectChip(),
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _controller,
                    minLines: 1,
                    maxLines: 4,
                    textInputAction: TextInputAction.send,
                    onSubmitted: (_) => _send(),
                    decoration: const InputDecoration(
                      hintText: 'Type a message or hold to speak',
                      border: InputBorder.none,
                      filled: false,
                      contentPadding: EdgeInsets.zero,
                    ),
                  ),
                ),
                const SizedBox(width: 6),
                ValueListenableBuilder<TextEditingValue>(
                  valueListenable: _controller,
                  builder: (_, value, __) {
                    final canSend = value.text.trim().isNotEmpty &&
                        !_c.sending &&
                        !_c.loadingChat;
                    return IconButton.filled(
                      onPressed: canSend ? _send : null,
                      style: IconButton.styleFrom(
                        backgroundColor: AppColors.accent,
                        foregroundColor: Colors.black,
                        disabledBackgroundColor: AppColors.accentDim,
                      ),
                      icon: const Icon(Icons.arrow_upward_rounded),
                    );
                  },
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  /// "/Project title" inside the input. Tap it to choose another project.
  /// With no project loaded it shows "/default_project" in the app's main color.
  Widget _projectChip() {
    final project = _c.selectedProject;
    return InkWell(
      borderRadius: BorderRadius.circular(8),
      onTap: _openProjectPicker,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Flexible(
              child: Text.rich(
                TextSpan(
                  children: [
                    const TextSpan(
                      text: '/',
                      style: TextStyle(
                          color: AppColors.accent, fontWeight: FontWeight.w700),
                    ),
                    TextSpan(
                      text: project?.title ?? 'default_project',
                      style: TextStyle(
                        color: project == null
                            ? AppColors.accent
                            : AppColors.textPrimary,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontSize: 14),
              ),
            ),
            const SizedBox(width: 4),
            const Icon(Icons.unfold_more_rounded,
                size: 16, color: AppColors.textSecondary),
          ],
        ),
      ),
    );
  }

  Future<void> _openProjectPicker() async {
    FocusScope.of(context).unfocus();
    final picked = await showModalBottomSheet<Project>(
      context: context,
      isScrollControlled: true,
      backgroundColor: AppColors.surface,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (_) => _ProjectPicker(controller: _c),
    );
    if (picked != null) _c.selectProject(picked);
  }
}

/// Bottom sheet listing the user's projects.
class _ProjectPicker extends StatelessWidget {
  const _ProjectPicker({required this.controller});

  final ChatController controller;

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: ConstrainedBox(
        constraints: BoxConstraints(
          maxHeight: MediaQuery.of(context).size.height * 0.6,
        ),
        child: AnimatedBuilder(
          animation: controller,
          builder: (context, _) => Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Center(
                child: Container(
                  margin: const EdgeInsets.only(top: 10, bottom: 14),
                  width: 40,
                  height: 4,
                  decoration: BoxDecoration(
                    color: AppColors.divider,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
              ),
              const Padding(
                padding: EdgeInsets.symmetric(horizontal: 20),
                child: Text(
                  'Choose a project',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
                ),
              ),
              const Padding(
                padding: EdgeInsets.fromLTRB(20, 4, 20, 10),
                child: Text(
                  'The AI answers using this project.',
                  style: TextStyle(color: AppColors.textSecondary, fontSize: 13),
                ),
              ),
              Flexible(child: _list(context)),
            ],
          ),
        ),
      ),
    );
  }

  Widget _list(BuildContext context) {
    if (controller.loadingProjects) {
      return const Padding(
        padding: EdgeInsets.all(32),
        child: Center(child: CircularProgressIndicator()),
      );
    }

    if (controller.projects.isEmpty) {
      return Padding(
        padding: const EdgeInsets.fromLTRB(24, 16, 24, 28),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              controller.projectsError ??
                  'No projects yet. Upload a PDF to get started.',
              textAlign: TextAlign.center,
              style: const TextStyle(color: AppColors.textSecondary),
            ),
            if (controller.projectsError != null)
              TextButton(
                onPressed: controller.loadProjects,
                child: const Text('Try again'),
              ),
          ],
        ),
      );
    }

    return ListView.builder(
      shrinkWrap: true,
      padding: const EdgeInsets.fromLTRB(10, 0, 10, 16),
      itemCount: controller.projects.length,
      itemBuilder: (context, i) {
        final p = controller.projects[i];
        final selected = p.id == controller.selectedProject?.id;
        return Padding(
          padding: const EdgeInsets.symmetric(vertical: 2),
          child: Material(
            color: selected ? AppColors.accentDim : Colors.transparent,
            borderRadius: BorderRadius.circular(14),
            child: ListTile(
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(14),
              ),
              leading: Container(
                width: 40,
                height: 40,
                decoration: BoxDecoration(
                  color: AppColors.surfaceLight,
                  borderRadius: BorderRadius.circular(10),
                ),
                child: const Icon(Icons.menu_book_outlined,
                    size: 20, color: AppColors.accent),
              ),
              title: Text(
                p.title,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                  fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
                ),
              ),
              subtitle: p.dateLabel.isEmpty
                  ? null
                  : Text(
                      p.dateLabel,
                      style: const TextStyle(
                          color: AppColors.textSecondary, fontSize: 12),
                    ),
              trailing: selected
                  ? const Icon(Icons.check_circle_rounded,
                      color: AppColors.accent)
                  : null,
              onTap: () => Navigator.of(context).pop(p),
            ),
          ),
        );
      },
    );
  }
}