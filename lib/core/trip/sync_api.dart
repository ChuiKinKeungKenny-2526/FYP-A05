import '../net/api_client.dart';

class ConfirmOutcome {
  const ConfirmOutcome({required this.ok, required this.syncPosted, this.reason});

  final bool ok;
  final bool syncPosted;
  final String? reason;
}

class ReportOutcome {
  const ReportOutcome({
    required this.ok,
    required this.posted,
    this.reason,
    this.demoIsolated = false,
  });

  final bool ok;
  final bool posted;
  final String? reason;
  final bool demoIsolated;
}

abstract class SyncApi {
  Future<CallOutcome> syncDriverConfirmed(String sessionId, int timestampSec, {ParkedEventIdentity identity = ParkedEventIdentity.legacy});
  Future<CallOutcome> submitTripReport({
    required String sessionId,
    required String carparkId,
    required String ratingTag,
    required String perkStatusTag,
    required String perkNotes,
    required int tripTimestampSec,
    List<String> issueTags = const [],
    String? configVersion,
    String? experimentArm,
  });
  Future<CallOutcome> submitDemoReport({
    required String sessionId,
    required String carparkId,
    required String scenarioId,
    required String ratingTag,
    required String perkStatusTag,
    required String perkNotes,
    required int tripTimestampSec,
    List<String> issueTags = const [],
  });
}

abstract class NetworkStatusProvider {
  bool isOnline();
}
