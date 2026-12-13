import 'package:flutter/foundation.dart';

import '../../core/utils/api_helper.dart';
import '../../models/chat_models.dart';
import '../../models/library_models.dart';
import '../../models/user_models.dart';

/// All chat state + API calls, so the screen and the side drawer share one source.
///
/// - Chat tab:        ChatController()
///     the user picks the project the AI answers from (defaults to the newest one)
/// - Reader "Ask AI": ChatController(projectId: ..., chunkId: ..., contextText: ...)
///     locked to that project and part, no picker. It is saved to the chat
///     history like any other chat.
class ChatController extends ChangeNotifier {
  ChatController({
    this.projectId,
    this.chunkId,
    this.contextText,
  });

  final int? projectId;
  final int? chunkId;
  final String? contextText;

  /// true when opened from the reader: the project is fixed.
  bool get locked => projectId != null;

  List<ChatHistoryItem> histories = [];
  List<ChatMsg> messages = [];
  int? activeChatId; // null = a new chat that has not been saved yet
  String? username;

  // projects the user can pick from (chat tab only)
  List<Project> projects = [];
  Project? selectedProject;
  bool loadingProjects = false;
  String? projectsError;

  bool loadingHistories = false;
  bool loadingChat = false;
  bool sending = false;
  String? historiesError;

  bool _historiesLoaded = false;
  bool _userPicked = false; // true once the user chose a project themselves
  bool _disposed = false;
  int _epoch = 0; // bumps whenever the user switches chat, to drop stale replies

  bool get _hasContext => (contextText ?? '').trim().isNotEmpty;

  /// The project id the next message is sent with.
  int? get activeProjectId => locked ? projectId : selectedProject?.id;

  @override
  void notifyListeners() {
    if (!_disposed) super.notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }

  // ------------------------------------------------------------------ load
  /// Safe to call repeatedly. The chat tab calls it every time it is opened, so
  /// new chats (including ones started from the reader) and new uploads show up.
  Future<void> ensureLoaded() async {
    await Future.wait([
      if (username == null) _loadUsername(),
      if (!locked) loadHistories(),
      if (!locked) loadProjects(),
    ]);
  }

  Future<void> _loadUsername() async {
    final res = await ApiHelper.get<UserProfile>(
      '/user/me',
      parser: UserProfile.fromJson,
      showError: false,
    );
    if (res.isSuccess && res.data != null) {
      username = res.data!.displayName;
      notifyListeners();
    }
  }

  Future<void> loadHistories() async {
    loadingHistories = !_historiesLoaded; // spinner only the first time
    notifyListeners();

    final res = await ApiHelper.get<List<ChatHistoryItem>>(
      '/chat/histories',
      parser: ChatHistoryItem.listFromJson,
      showError: false,
    );

    loadingHistories = false;
    if (res.isSuccess) {
      histories = res.data ?? [];
      historiesError = null;
      _historiesLoaded = true;
    } else {
      historiesError = res.error;
    }
    notifyListeners();
  }

  Future<void> loadProjects() async {
    loadingProjects = projects.isEmpty; // spinner only when there is nothing to show yet
    notifyListeners();

    final res = await ApiHelper.get<List<Project>>(
      '/library/all_projects',
      parser: (json) => extractList(json)
          .map((e) => Project.fromJson(Map<String, dynamic>.from(e as Map)))
          .toList(),
      showError: false,
    );

    loadingProjects = false;
    if (res.isSuccess) {
      projectsError = null;
      projects = [...?res.data]..sort(_newestFirst);

      // keep the user's choice if it still exists, otherwise default to the newest
      final current = _byId(projects, selectedProject?.id);
      if (current != null && _userPicked) {
        selectedProject = current;
      } else {
        selectedProject = projects.isEmpty ? null : projects.first;
        _userPicked = false;
      }
    } else {
      projectsError = res.error;
    }
    notifyListeners();
  }

  static int _newestFirst(Project a, Project b) {
    final zero = DateTime.fromMillisecondsSinceEpoch(0);
    final byDate = (b.createdAt ?? zero).compareTo(a.createdAt ?? zero);
    return byDate != 0 ? byDate : b.id.compareTo(a.id);
  }

  static Project? _byId(List<Project> list, int? id) {
    if (id == null) return null;
    for (final p in list) {
      if (p.id == id) return p;
    }
    return null;
  }

  void selectProject(Project p) {
    selectedProject = p;
    _userPicked = true;
    notifyListeners();
  }

  // --------------------------------------------------------- chat switching
  void newChat() {
    _epoch++;
    activeChatId = null;
    messages = [];
    sending = false;
    loadingChat = false;
    notifyListeners();
  }

  Future<void> openChat(int chatId) async {
    if (chatId == activeChatId && !loadingChat) return;
    final epoch = ++_epoch;
    activeChatId = chatId;
    messages = [];
    sending = false;
    loadingChat = true;
    notifyListeners();

    final res = await ApiHelper.get<ChatThread>(
      '/chat/histories/$chatId/messages',
      parser: ChatThread.fromJson,
      showError: false,
    );

    if (epoch != _epoch) return; // user already moved on
    loadingChat = false;
    if (res.isSuccess && res.data != null) {
      messages = res.data!.messages;
      // reselect the project this chat was using, if it still exists
      final project = _byId(projects, res.data!.projectId);
      if (project != null) {
        selectedProject = project;
        _userPicked = true;
      }
    } else {
      messages = [
        ChatMsg(
          ChatRole.assistant,
          res.error ?? 'Could not load this chat.',
          isError: true,
        ),
      ];
    }
    notifyListeners();
  }

  Future<bool> deleteChat(int chatId) async {
    final res = await ApiHelper.delete<bool>(
      '/chat/histories/$chatId',
      parser: (_) => true,
    );
    if (!res.isSuccess) return false;

    histories = histories.where((h) => h.id != chatId).toList();
    if (activeChatId == chatId) {
      newChat(); // notifies
    } else {
      notifyListeners();
    }
    return true;
  }

  // ------------------------------------------------------------------ send
  Future<void> send(String text) async {
    final question = text.trim();
    if (question.isEmpty || sending || loadingChat) return;

    final epoch = _epoch;
    messages = [...messages, ChatMsg(ChatRole.user, question)];
    sending = true;
    notifyListeners();

    final res = await ApiHelper.post<ChatReply>(
      '/chat/chat',
      showLoader: false, // the typing bubble is the loading indicator
      body: {
        'message': question,
        'project_id': activeProjectId,
        'chunk_id': chunkId, // only the reader sends a part number
        if (_hasContext) 'context': contextText,
        if (activeChatId != null) 'chat_id': activeChatId,
        if (activeChatId == null) 'new_chat': true,
      },
      parser: ChatReply.fromJson,
    );

    // The user opened another chat while we waited: the reply was still saved
    // on the server, so just refresh the list and leave the screen alone.
    if (epoch != _epoch) {
      if (!locked) loadHistories();
      return;
    }

    sending = false;
    final reply = res.data;
    if (res.isSuccess && reply != null && reply.reply.isNotEmpty) {
      messages = [...messages, ChatMsg(ChatRole.assistant, reply.reply)];
      if (reply.chatId != null) activeChatId = reply.chatId;
    } else {
      messages = [
        ...messages,
        ChatMsg(
          ChatRole.assistant,
          res.error ?? 'Something went wrong. Please try again.',
          isError: true,
        ),
      ];
    }
    notifyListeners();

    if (!locked) loadHistories(); // new title / new order in the drawer
  }
}