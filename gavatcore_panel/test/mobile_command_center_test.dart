import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gavatcore_panel/mobile_command_center.dart';

void main() {
  testWidgets('switches mobile destinations', (tester) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(const MaterialApp(home: MobileCommandCenter(
      pages: [Text('home content'), Text('bot content'), Text('lab content'), Text('settings content')],
    )));
    expect(find.text('home content'), findsOneWidget);
    await tester.tap(find.text('AI Lab'));
    await tester.pumpAndSettle();
    expect(find.text('lab content'), findsOneWidget);
    expect(find.text('home content'), findsNothing);
  });
}
