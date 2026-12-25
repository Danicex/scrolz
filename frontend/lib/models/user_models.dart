// lib/models/user_models.dart

Map<String, dynamic> _unwrap(dynamic json, String key) {
  final m = Map<String, dynamic>.from(json as Map);
  final inner = m[key];
  return inner is Map ? Map<String, dynamic>.from(inner) : m;
}

DateTime? _date(dynamic v) => v is String ? DateTime.tryParse(v)?.toLocal() : null;

/// "VOICE_1" / "voice_1" -> "Voice 1"
String prettify(dynamic v) {
  final s = v?.toString() ?? '';
  if (s.isEmpty) return '-';
  return s
      .split('_')
      .where((p) => p.isNotEmpty)
      .map((p) => p[0].toUpperCase() + p.substring(1).toLowerCase())
      .join(' ');
}

String formatDate(DateTime? d) {
  if (d == null) return '-';
  const m = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return '${m[d.month - 1]} ${d.day}, ${d.year}';
}

class UserProfile {
  final int id;
  final String email;
  final String? username;
  final DateTime? createdAt;

  const UserProfile({
    required this.id,
    required this.email,
    this.username,
    this.createdAt,
  });

  String get displayName =>
      (username != null && username!.isNotEmpty) ? username! : email.split('@').first;

  String get initials {
    final parts = displayName.trim().split(RegExp(r'[\s._-]+')).where((p) => p.isNotEmpty).toList();
    if (parts.isEmpty) return '?';
    if (parts.length == 1) return parts.first.substring(0, 1).toUpperCase();
    return (parts[0][0] + parts[1][0]).toUpperCase();
  }

  factory UserProfile.fromJson(dynamic json) {
    final m = _unwrap(json, 'user');
    return UserProfile(
      id: (m['id'] as num?)?.toInt() ?? 0,
      email: m['email'] as String? ?? '',
      username: m['username'] as String?,
      createdAt: _date(m['created_at']),
    );
  }
}

class UserSettings {
  // RAW enum values exactly as the backend stores them ("voice_1", "video_tmplt_2", ...).
  // Use prettify(...) only when showing them.
  final String voice;
  final String bgSound;
  final String bgColor; // hex
  final String captionFont;
  final String captionColor;
  final int captionSize;
  final String videoTemplate;

  const UserSettings({
    required this.voice,
    required this.bgSound,
    required this.bgColor,
    required this.captionFont,
    required this.captionColor,
    required this.captionSize,
    required this.videoTemplate,
  });

  factory UserSettings.fromJson(dynamic json) {
    final m = _unwrap(json, 'settings');
    return UserSettings(
      voice: m['voice'] as String? ?? 'voice_1',
      bgSound: m['bg_sound'] as String? ?? 'sound_1',
      bgColor: m['bg_color'] as String? ?? '#000000',
      captionFont: m['caption_font'] as String? ?? 'font_1',
      captionColor: m['caption_color'] as String? ?? 'color_1',
      captionSize: (m['caption_size'] as num?)?.toInt() ?? 16,
      videoTemplate: m['video_template'] as String? ?? 'video_tmplt_1',
    );
  }

  /// Same keys the backend PUT /settings expects.
  Map<String, dynamic> toJson() => {
        'voice': voice,
        'bg_sound': bgSound,
        'bg_color': bgColor,
        'caption_font': captionFont,
        'caption_color': captionColor,
        'caption_size': captionSize,
        'video_template': videoTemplate,
      };
}

class UserBilling {
  final int tokenBalance;
  final bool autoBilling;
  final DateTime? updatedAt;

  const UserBilling({
    required this.tokenBalance,
    required this.autoBilling,
    this.updatedAt,
  });

  factory UserBilling.fromJson(dynamic json) {
    final m = _unwrap(json, 'billing');
    return UserBilling(
      tokenBalance: (m['token_balance'] as num?)?.toInt() ?? 0,
      autoBilling: m['auto_billing_enabled'] as bool? ?? false,
      updatedAt: _date(m['updated_at']),
    );
  }
}

/// Matches ActivityType in the backend (server/model.py).
class ActivityType {
  static const viewedProject = 'viewed_project';
  static const createdProject = 'created_project';
  static const playedPodcast = 'played_podcast';
  static const playedAudio = 'played_audio';
  static const watchedVideo = 'watched_video';
  static const tookQuiz = 'took_quiz';
  static const other = 'other';
}

class UserActivity {
  final int id;
  final String type; // one of ActivityType
  final int? projectId;
  final String action;
  final Map<String, dynamic> data; // type-specific extras
  final String status; // raw, lower-cased
  final DateTime? createdAt;

  const UserActivity({
    required this.id,
    required this.type,
    required this.action,
    required this.status,
    this.projectId,
    this.data = const {},
    this.createdAt,
  });

  factory UserActivity.fromJson(Map<String, dynamic> m) => UserActivity(
        id: (m['id'] as num?)?.toInt() ?? 0,
        type: m['type'] as String? ?? ActivityType.other,
        projectId: (m['project_id'] as num?)?.toInt(),
        action: m['action'] as String? ?? '',
        data: m['data'] is Map ? Map<String, dynamic>.from(m['data'] as Map) : const {},
        status: (m['status']?.toString() ?? 'completed').toLowerCase(),
        createdAt: _date(m['created_at']),
      );

  /// Project title saved with the event, if any.
  String? get projectTitle => data['title'] as String?;

  /// Second line under the title, built from `data`.
  String get details {
    final parts = <String>[
      if (projectTitle != null) projectTitle!,
      if (data['part'] != null) 'Part ${data['part']}',
      if (data['score'] != null && data['total'] != null)
        'Score ${data['score']}/${data['total']}',
    ];
    return parts.join(' · ');
  }

  /// Accepts a bare list, or {"activities": [...]} / {"data": [...]} / {"items": [...]}.
  static List<UserActivity> listFromJson(dynamic json) {
    dynamic list = json;
    if (json is Map) {
      list = json['activities'] ?? json['data'] ?? json['items'] ?? [];
    }
    return (list as List)
        .map((e) => UserActivity.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
  }
}
