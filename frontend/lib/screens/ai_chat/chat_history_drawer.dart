import 'package:flutter/material.dart';

import '../../core/theme/app_theme.dart';
import '../../core/utils/api_helper.dart';
import '../../models/chat_models.dart';
import 'chat_controller.dart';

/// Side drawer listing every saved chat. Opens with a swipe from the left edge
/// or the burger icon in the header (both only while the chat tab is open).
class ChatHistoryDrawer extends StatelessWidget {
  const ChatHistoryDrawer({super.key, required this.controller});

  final ChatController controller;

  @override
  Widget build(BuildContext context) {
    return Drawer(
      backgroundColor: AppColors.background,
      width: MediaQuery.of(context).size.width * 0.82,
      shape: const RoundedRectangleBorder(),
      child: SafeArea(
        child: AnimatedBuilder(
          animation: controller,
          builder: (context, _) => Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Padding(
                padding: EdgeInsets.fromLTRB(20, 20, 20, 14),
                child: Text(
                  'Chats',
                  style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700),
                ),
              ),
              _newChatButton(context),
              const SizedBox(height: 18),
              const Padding(
                padding: EdgeInsets.symmetric(horizontal: 20),
                child: Text(
                  'HISTORY',
                  style: TextStyle(
                    fontSize: 12,
                    letterSpacing: 1.2,
                    color: AppColors.textSecondary,
                  ),
                ),
              ),
              const SizedBox(height: 6),
              Expanded(child: _body(context)),
            ],
          ),
        ),
      ),
    );
  }

  Widget _newChatButton(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 16),
      child: SizedBox(
        width: double.infinity,
        child: FilledButton.icon(
          onPressed: () {
            Navigator.of(context).pop(); // close the drawer
            controller.newChat();
          },
          icon: const Icon(Icons.add_rounded),
          label: const Text('New chat'),
          style: FilledButton.styleFrom(
            backgroundColor: AppColors.accent,
            foregroundColor: Colors.black,
            padding: const EdgeInsets.symmetric(vertical: 14),
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(16),
            ),
          ),
        ),
      ),
    );
  }

  Widget _body(BuildContext context) {
    if (controller.loadingHistories) {
      return const Center(child: CircularProgressIndicator());
    }

    if (controller.historiesError != null && controller.histories.isEmpty) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                controller.historiesError!,
                textAlign: TextAlign.center,
                style: const TextStyle(color: AppColors.textSecondary),
              ),
              const SizedBox(height: 12),
              TextButton(
                onPressed: controller.loadHistories,
                child: const Text('Try again'),
              ),
            ],
          ),
        ),
      );
    }

    if (controller.histories.isEmpty) {
      return const Center(
        child: Text(
          'No chats yet',
          style: TextStyle(color: AppColors.textSecondary),
        ),
      );
    }

    // histories arrive newest first; add a heading whenever the day-group changes
    final rows = <Object>[];
    String? lastGroup;
    for (final h in controller.histories) {
      final g = _group(h.updatedAt);
      if (g != lastGroup) {
        rows.add(g);
        lastGroup = g;
      }
      rows.add(h);
    }

    return ListView.builder(
      padding: const EdgeInsets.fromLTRB(10, 0, 10, 16),
      itemCount: rows.length,
      itemBuilder: (context, i) {
        final row = rows[i];
        if (row is String) {
          return Padding(
            padding: const EdgeInsets.fromLTRB(10, 14, 10, 6),
            child: Text(
              row,
              style: const TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w600,
                color: AppColors.textSecondary,
              ),
            ),
          );
        }
        return _tile(context, row as ChatHistoryItem);
      },
    );
  }

  Widget _tile(BuildContext context, ChatHistoryItem h) {
    final selected = h.id == controller.activeChatId;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Material(
        color: selected ? AppColors.accentDim : Colors.transparent,
        borderRadius: BorderRadius.circular(14),
        child: InkWell(
          borderRadius: BorderRadius.circular(14),
          onTap: () {
            Navigator.of(context).pop(); // close the drawer
            controller.openChat(h.id);
          },
          child: Padding(
            padding: const EdgeInsets.only(left: 14),
            child: Row(
              children: [
                Icon(
                  Icons.chat_bubble_outline_rounded,
                  size: 18,
                  color: selected ? AppColors.accent : AppColors.textSecondary,
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    h.title,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
                      color: selected
                          ? AppColors.accent
                          : AppColors.textPrimary,
                    ),
                  ),
                ),
                IconButton(
                  icon: const Icon(Icons.delete_outline_rounded, size: 20),
                  color: AppColors.textSecondary,
                  onPressed: () => _confirmDelete(context, h),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Future<void> _confirmDelete(BuildContext context, ChatHistoryItem h) async {
    final ok = await ApiHelper.confirm(
      context,
      title: 'Delete chat?',
      message: '"${h.title}" and all its messages will be removed.',
      confirmText: 'Delete',
    );
    if (!ok) return;
    final deleted = await controller.deleteChat(h.id);
    if (!deleted && context.mounted) {
      await ApiHelper.showMessageDialog(
        context,
        title: 'Error',
        message: 'Could not delete this chat. Please try again.',
        isError: true,
      );
    }
  }

  static String _group(DateTime? d) {
    if (d == null) return 'Earlier';
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    final day = DateTime(d.year, d.month, d.day);
    final diff = today.difference(day).inDays;
    if (diff <= 0) return 'Today';
    if (diff == 1) return 'Yesterday';
    if (diff < 7) return 'Previous 7 days';
    return 'Earlier';
  }
}