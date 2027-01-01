/// Lightweight structured model capturing implicit driver interaction signals
/// linked to the active scoring config version and experiment arm.
///
/// Buffered locally in memory only (no unimplemented backend endpoint calls).
class ScoringInteractionSignal {
  const ScoringInteractionSignal({
    required this.sessionId,
    required this.configVersion,
    required this.experimentArm,
    required this.selectedRankIndex,
    required this.isRerouteOrAbandon,
    required this.timestamp,
    this.carparkId,
    this.eventType,
  });

  final String sessionId;
  final String configVersion;
  final String experimentArm;

  /// 0-based index of the selected recommendation card, or `null` when
  /// re-searching, expanding radius, or abandoning without selecting a card.
  final int? selectedRankIndex;

  /// Whether this interaction indicates a re-search, switch, or abandonment.
  final bool isRerouteOrAbandon;

  final DateTime timestamp;
  final String? carparkId;
  final String? eventType;

  /// True when the driver directly selected the top-ranked card without
  /// re-routing or abandoning.
  bool get selectedTop1 => selectedRankIndex == 0 && !isRerouteOrAbandon;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'session_id': sessionId,
        'config_version': configVersion,
        'experiment_arm': experimentArm,
        'selected_rank_index': selectedRankIndex,
        'is_reroute_or_abandon': isRerouteOrAbandon,
        'timestamp': timestamp.toUtc().toIso8601String(),
        if (carparkId != null) 'carpark_id': carparkId,
        if (eventType != null) 'event_type': eventType,
      };

  factory ScoringInteractionSignal.fromJson(Map<String, dynamic> json) {
    final rawRank = json['selected_rank_index'];
    final int? selectedRankIndex = rawRank is int
        ? rawRank
        : (rawRank is double && rawRank.isFinite && rawRank % 1 == 0
            ? rawRank.toInt()
            : null);

    final rawTs = json['timestamp'];
    final parsedTs = rawTs is String ? DateTime.tryParse(rawTs)?.toUtc() : null;

    return ScoringInteractionSignal(
      sessionId: json['session_id'] is String ? json['session_id'] as String : '',
      configVersion: json['config_version'] is String
          ? json['config_version'] as String
          : 'default',
      experimentArm: json['experiment_arm'] is String
          ? json['experiment_arm'] as String
          : 'active',
      selectedRankIndex: selectedRankIndex,
      isRerouteOrAbandon: json['is_reroute_or_abandon'] == true,
      timestamp: parsedTs ?? DateTime.fromMillisecondsSinceEpoch(0, isUtc: true),
      carparkId: json['carpark_id'] is String ? json['carpark_id'] as String : null,
      eventType: json['event_type'] is String ? json['event_type'] as String : null,
    );
  }
}

/// Bounded in-memory ring buffer for local [ScoringInteractionSignal] records.
class ScoringInteractionSignalBuffer {
  ScoringInteractionSignalBuffer({this.maxEntries = 50})
      : assert(maxEntries > 0);

  final int maxEntries;
  final List<ScoringInteractionSignal> _entries = <ScoringInteractionSignal>[];

  List<ScoringInteractionSignal> get entries =>
      List<ScoringInteractionSignal>.unmodifiable(_entries);

  int get length => _entries.length;

  void record(ScoringInteractionSignal signal) {
    if (_entries.length >= maxEntries) {
      _entries.removeAt(0);
    }
    _entries.add(signal);
  }

  void clear() {
    _entries.clear();
  }
}
