import '../net/api_client.dart';
import 'sync_api.dart';

class ApiClientSyncApi implements SyncApi {
  ApiClientSyncApi(this.client, {ApiClient? demoReportClient}) : _demoReportClient = demoReportClient ?? client;

  final ApiClient client;
  final ApiClient _demoReportClient;

  @override
  Future<CallOutcome> syncDriverConfirmed(String sessionId, int timestampSec, {ParkedEventIdentity identity = ParkedEventIdentity.legacy}) {
    return client.syncDriverConfirmed(sessionId, timestampSec, identity: identity);
  }

  @override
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
  }) {
    return client.submitTripReport(
      sessionId: sessionId,
      carparkId: carparkId,
      ratingTag: ratingTag,
      perkStatusTag: perkStatusTag,
      perkNotes: perkNotes,
      tripTimestampSec: tripTimestampSec,
      issueTags: issueTags,
      configVersion: configVersion,
      experimentArm: experimentArm,
    );
  }

  @override
  Future<CallOutcome> submitDemoReport({
    required String sessionId,
    required String carparkId,
    required String scenarioId,
    required String ratingTag,
    required String perkStatusTag,
    required String perkNotes,
    required int tripTimestampSec,
    List<String> issueTags = const [],
  }) {
    return _demoReportClient.submitDemoReport(
      sessionId: sessionId,
      carparkId: carparkId,
      scenarioId: scenarioId,
      ratingTag: ratingTag,
      perkStatusTag: perkStatusTag,
      perkNotes: perkNotes,
      tripTimestampSec: tripTimestampSec,
      issueTags: issueTags,
    );
  }
}
