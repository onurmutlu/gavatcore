import 'package:flutter/material.dart';

class MobileCommandCenter extends StatefulWidget {
  const MobileCommandCenter({super.key, required this.pages});
  final List<Widget> pages;

  @override
  State<MobileCommandCenter> createState() => _MobileCommandCenterState();
}

class _MobileCommandCenterState extends State<MobileCommandCenter> {
  int selected = 0;
  static const labels = ['Merkez', 'Botlar', 'AI Lab', 'Ayarlar'];
  static const icons = [Icons.dashboard_outlined, Icons.smart_toy_outlined,
    Icons.psychology_outlined, Icons.settings_outlined];

  @override
  Widget build(BuildContext context) {
    if (widget.pages.length != labels.length) {
      return const Scaffold(body: Center(child: Text('Panel yapılandırması eksik')));
    }
    final wide = MediaQuery.sizeOf(context).width >= 800;
    final body = IndexedStack(index: selected, children: widget.pages);
    return Scaffold(
      appBar: AppBar(title: const Text('GAVATCORE / AI')),
      body: SafeArea(
        child: wide ? Row(children: [
          NavigationRail(
            selectedIndex: selected,
            onDestinationSelected: (i) => setState(() => selected = i),
            labelType: NavigationRailLabelType.all,
            destinations: List.generate(labels.length, (i) =>
              NavigationRailDestination(icon: Icon(icons[i]), label: Text(labels[i]))),
          ),
          const VerticalDivider(width: 1),
          Expanded(child: body),
        ]) : body,
      ),
      bottomNavigationBar: wide ? null : NavigationBar(
        selectedIndex: selected,
        onDestinationSelected: (i) => setState(() => selected = i),
        destinations: List.generate(labels.length, (i) =>
          NavigationDestination(icon: Icon(icons[i]), label: labels[i])),
      ),
    );
  }
}
