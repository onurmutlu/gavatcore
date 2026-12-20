import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'core/providers/auth_provider.dart';

class MobileBotInventory extends ConsumerStatefulWidget {
  const MobileBotInventory({super.key});
  @override
  ConsumerState<MobileBotInventory> createState() => _MobileBotInventoryState();
}

class _MobileBotInventoryState extends ConsumerState<MobileBotInventory> {
  late Future<List<Map<String, dynamic>>> request;
  @override
  void initState() {
    super.initState();
    request = load();
  }
  Future<List<Map<String, dynamic>>> load() async {
    final api = ref.read(apiServiceProvider);
    return await api.getUserBots();
  }
  Future<void> refresh() async {
    setState(() => request = load());
    try { await request; } catch (_) {}
  }
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Bot Manager'), actions: [
      IconButton(onPressed: refresh, icon: const Icon(Icons.refresh)),
    ]),
    body: FutureBuilder<List<Map<String, dynamic>>>(
      future: request,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done) {
          return const Center(child: CircularProgressIndicator());
        }
        if (snapshot.hasError) {
          return Center(child: TextButton(onPressed: refresh,
            child: const Text('API erişilemiyor. Tekrar dene.')));
        }
        final bots = snapshot.data ?? [];
        return RefreshIndicator(onRefresh: refresh, child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.all(16),
          children: [
            Text('${bots.length} kayıtlı bot', style: Theme.of(context).textTheme.headlineSmall),
            if (bots.isEmpty) const ListTile(title: Text('Henüz bot yok')),
            for (final bot in bots) Card(child: ListTile(
              leading: const Icon(Icons.smart_toy_outlined),
              title: Text((bot['bot_name'] ?? 'İsimsiz bot').toString()),
              subtitle: Text('ID: ${bot['id'] ?? "—"}'),
            )),
          ],
        ));
      },
    ),
  );
}
