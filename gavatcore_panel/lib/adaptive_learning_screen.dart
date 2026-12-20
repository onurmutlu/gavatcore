import 'package:flutter/material.dart';

class AdaptiveLearningScreen extends StatefulWidget {
  final Future<List<Map<String, dynamic>>> Function(String status) load;
  final Future<void> Function(int id, String status) review;
  const AdaptiveLearningScreen({super.key, required this.load, required this.review});
  @override
  State<AdaptiveLearningScreen> createState() => _AdaptiveLearningScreenState();
}

class _AdaptiveLearningScreenState extends State<AdaptiveLearningScreen> {
  String status = 'pending';
  late Future<List<Map<String, dynamic>>> rows;
  bool busy = false;
  @override
  void initState() {
    super.initState();
    rows = widget.load(status);
  }
  void refresh() => setState(() => rows = widget.load(status));
  Future<void> change(int id, String next) async {
    if (busy) return;
    setState(() => busy = true);
    try {
      await widget.review(id, next);
      if (mounted) refresh();
    } catch (_) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('İşlem başarısız.')));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Adaptive Learning')),
    body: Column(children: [
      DropdownButton<String>(value: status,
        items: const [
          DropdownMenuItem(value: 'pending', child: Text('Aday')),
          DropdownMenuItem(value: 'approved', child: Text('Onaylı')),
          DropdownMenuItem(value: 'archived', child: Text('Arşiv')),
        ],
        onChanged: busy ? null : (v) {
          if (v != null) setState(() {status = v; rows = widget.load(v);});
        }),
      Expanded(child: FutureBuilder<List<Map<String,dynamic>>>(
        future: rows, builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError) return Center(child: TextButton(
            onPressed: refresh, child: const Text('Tekrar dene')));
          final items = snapshot.data ?? [];
          if (items.isEmpty) return const Center(child: Text('Kural bulunamadı'));
          return ListView.builder(itemCount: items.length, itemBuilder: (context,i) {
            final rule = items[i];
            return ListTile(title: Text(rule['rule'].toString()),
              subtitle: Wrap(children: [
                for (final next in ['approved','archived','pending'])
                  if (next != status) TextButton(
                    onPressed: busy ? null : () => change(rule['id'] as int,next),
                    child: Text({'approved':'Onayla','archived':'Arşivle','pending':'Geri al'}[next]!))
              ]));
          });
        })),
    ]));
}
