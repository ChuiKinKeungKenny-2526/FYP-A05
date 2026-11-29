import 'dart:convert';
import 'dart:io';

import 'package:copilot/core/net/api_client.dart';
import 'package:copilot/core/net/fake_api_transport.dart';
import 'package:copilot/core/net/http_result.dart';
import 'package:flutter_test/flutter_test.dart';

const _expectedSha = '15aab205615ea56948d9f76105c2ce0ec2b5c82c';
const _localWindowsServer = r'C:\Users\kenny\HKP-local\r9-cloud-read-15aab20\server';

void main() {
  test('encoder json is the payload checked by cloud 15aab20', () async {
    final transport = FakeApiTransport([const HttpResult(statusCode: 200, bodyJson: '{}')]);
    final client = ApiClient(transport, sleeper: (_) async {});
    await client.submitTripReport(
      sessionId: 'sess-fake-0001',
      carparkId: 'CP_FAKE_001',
      ratingTag: 'GOOD',
      perkStatusTag: 'VALID',
      perkNotes: '測試備註😀',
      tripTimestampSec: 1792995600,
    );
    final appBody = transport.calls.single.body;
    const flatBody = '{"carpark_id":"CP_FAKE_001","rating_tag":"GOOD","perk_status_tag":"VALID","perk_notes":"","session_id":"sess-fake-0001","trip_timestamp":1792995600}';
    final dir = Directory.systemTemp.createTempSync('hkp-trip-report-');
    addTearDown(() {
      if (dir.existsSync()) {
        dir.deleteSync(recursive: true);
      }
    });
    final file = File('${dir.path}${Platform.pathSeparator}payload.json');
    final resultFile = File('${dir.path}${Platform.pathSeparator}result.json');
    file.writeAsStringSync(jsonEncode({'app_body': appBody, 'flat_body': flatBody}));
    const script = 'test/core/net/trip_report_cloud_contract.py';
    final cloudServer = await _resolveCloudServer();
    addTearDown(cloudServer.cleanup);
    final result = await _runPythonContract(
      script,
      file.path,
      cloudServer.serverPath,
      resultFile.path,
    );
    expect(result.exitCode, 0, reason: '${result.stdout}\n${result.stderr}');
    final report = jsonDecode(resultFile.readAsStringSync()) as Map<String, Object?>;
    final sent = jsonDecode(appBody) as Map<String, Object?>;
    expect(report['sha'], _expectedSha);
    expect(report['stored'], sent['feedback']);
    expect(report['success'], 200);
    expect(report['flat_status'], 422);
    expect((report['flat_error_count'] as num) > 0, isTrue);
    expect(report['duplicate_statuses'], [200, 200]);
    expect(report['duplicate_writes'], 2);
    expect(report['bad_enum_status'], 200);
    expect(report['midnight_status'], 200);
  });
}

class _CloudServer {
  const _CloudServer({required this.serverPath, required this.cleanup});

  final String serverPath;
  final Future<void> Function() cleanup;
}

Future<_CloudServer> _resolveCloudServer() async {
  final local = Directory(_localWindowsServer);
  if (local.existsSync()) {
    return _CloudServer(serverPath: local.path, cleanup: () async {});
  }

  final repoRoot = _findRepoRoot();
  final worktreeDir = Directory.systemTemp.createTempSync('hkp-cloud-15aab20-');
  final worktreePath = worktreeDir.path;
  worktreeDir.deleteSync(recursive: true);

  final add = await Process.run(
    'git',
    ['worktree', 'add', '--detach', worktreePath, _expectedSha],
    workingDirectory: repoRoot,
  );
  if (add.exitCode != 0) {
    if (Directory(worktreePath).existsSync()) {
      Directory(worktreePath).deleteSync(recursive: true);
    }
    throw StateError(
      'Failed to add a git worktree for $_expectedSha at $worktreePath: '
      '${add.stdout}\n${add.stderr}',
    );
  }

  Future<void> cleanup() async {
    final remove = await Process.run(
      'git',
      ['worktree', 'remove', '--force', worktreePath],
      workingDirectory: repoRoot,
    );
    if (remove.exitCode != 0 && Directory(worktreePath).existsSync()) {
      await Process.run('git', ['worktree', 'prune'], workingDirectory: repoRoot);
      if (Directory(worktreePath).existsSync()) {
        Directory(worktreePath).deleteSync(recursive: true);
      }
    }
  }

  return _CloudServer(
    serverPath: '$worktreePath${Platform.pathSeparator}server',
    cleanup: cleanup,
  );
}

String _findRepoRoot() {
  var dir = Directory.current;
  while (true) {
    final gitDir = Directory('${dir.path}${Platform.pathSeparator}.git');
    final gitFile = File('${dir.path}${Platform.pathSeparator}.git');
    if (gitDir.existsSync() || gitFile.existsSync()) {
      return dir.path;
    }
    final parent = dir.parent;
    if (parent.path == dir.path) {
      throw StateError(
        'Could not find a git repository root from ${Directory.current.path}',
      );
    }
    dir = parent;
  }
}

Future<ProcessResult> _runPythonContract(
  String script,
  String payloadPath,
  String server,
  String resultPath,
) async {
  const launchers = <List<String>>[
    ['python3'],
    ['py', '-3'],
    ['python'],
  ];
  Object? lastMissing;
  for (final launcher in launchers) {
    try {
      // If the interpreter starts, return even when the script exits
      // non-zero. Do not treat a failed contract as a missing binary.
      return await Process.run(
        launcher.first,
        [...launcher.skip(1), script, payloadPath, server, resultPath],
      );
    } on ProcessException catch (e) {
      if (_isMissingExecutable(e)) {
        lastMissing = e;
        continue;
      }
      rethrow;
    }
  }
  throw StateError(
    'No Python interpreter found (tried python3, py -3, then python): $lastMissing',
  );
}

bool _isMissingExecutable(ProcessException e) {
  if (e.errorCode == 2 || e.errorCode == 3) {
    return true;
  }
  final message = e.message.toLowerCase();
  return message.contains('no such file') ||
      message.contains('not found') ||
      message.contains('cannot find the file');
}
