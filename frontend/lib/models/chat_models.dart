// lib/models/chat_models.dart

enum ChatRole { user, assistant }

/// One bubble on screen. A backend ChatMessage row (question + answer)
/// becomes two of these.
class ChatMsg {
  const ChatMsg(this.role, this.text, {this.isError = false});
  final ChatRole role;
  final String text;
  final bool isError;

  /// [{question, answer}, ...] -> user bubble, assistant bubble, ...
  static List<ChatMsg> listFromJson(dynamic json) => [
        for (final m in (json as List)) ...[
          ChatMsg(ChatRole.user, m['question'] as String),
          ChatMsg(ChatRole.assistant, m['answer'] as String),
        ],
      ];
}

/// A whole saved chat: its bubbles, plus the project its latest message used
/// (so reopening a chat can reselect that project).
class ChatThread {
  const ChatThread(this.messages, this.projectId);
  final List<ChatMsg> messages;
  final int? projectId;

  factory ChatThread.fromJson(dynamic json) {
    final rows = json as List;
    int? projectId;
    for (final m in rows.reversed) {
      final v = m['project_id'];
      if (v is num) {
        projectId = v.toInt();
        break;
      }
    }
    return ChatThread(ChatMsg.listFromJson(rows), projectId);
  }
}

/// One row in the side drawer (a ChatHistory on the backend).
class ChatHistoryItem {
  const ChatHistoryItem({
    required this.id,
    required this.title,
    this.updatedAt,
  });

  final int id;
  final String title;
  final DateTime? updatedAt;

  factory ChatHistoryItem.fromJson(dynamic json) {
    final m = Map<String, dynamic>.from(json as Map);
    return ChatHistoryItem(
      id: (m['id'] as num).toInt(),
      title: (m['title'] as String?)?.trim().isNotEmpty == true
          ? m['title'] as String
          : 'New chat',
      updatedAt: _utcDate(m['updated_at']),
    );
  }

  static List<ChatHistoryItem> listFromJson(dynamic json) =>
      (json as List).map(ChatHistoryItem.fromJson).toList();
}

/// What POST /chat/chat returns.
class ChatReply {
  const ChatReply({required this.reply, this.chatId});
  final String reply;
  final int? chatId;

  factory ChatReply.fromJson(dynamic json) {
    final m = Map<String, dynamic>.from(json as Map);
    return ChatReply(
      reply: m['reply'] as String? ?? '',
      chatId: (m['chat_id'] as num?)?.toInt(),
    );
  }
}

/// The server stores UTC but sends it without a "Z", so add one before parsing.
DateTime? _utcDate(dynamic v) {
  if (v is! String) return null;
  final hasZone = v.endsWith('Z') || RegExp(r'[+-]\d\d:\d\d$').hasMatch(v);
  return DateTime.tryParse(hasZone ? v : '${v}Z')?.toLocal();
}