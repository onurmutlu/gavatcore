import 'package:flutter/material.dart';

/// 🤖 Conversation Analytics Dashboard Page (Phase 2)
/// Visualizes natural conversation metrics, live reply tracking, category performance,
/// and AI engine auto-learning status.
class ConversationAnalyticsPage extends StatefulWidget {
  const ConversationAnalyticsPage({super.key});

  @override
  State<ConversationAnalyticsPage> createState() =>
      _ConversationAnalyticsPageState();
}

class _ConversationAnalyticsPageState extends State<ConversationAnalyticsPage> {
  bool _isLoading = false;

  // Mock / Initial real-time state for demonstration & dashboard integration
  final Map<String, dynamic> _stats = {
    'total_sent': 48,
    'total_replies': 22,
    'reply_rate': 45.8,
    'avg_latency': 64.2,
    'dm_conversions': 8,
    'avg_engagement': 2.85,
    'ban_risk': 0.04,
    'is_peak_hours': true,
  };

  final List<Map<String, dynamic>> _categoryData = [
    {
      'name': 'Grup Aktivitesi',
      'sent': 15,
      'replies': 9,
      'rate': 60.0,
      'color': Colors.blue,
      'icon': Icons.groups_rounded,
    },
    {
      'name': 'Samimi Sohbet',
      'sent': 14,
      'replies': 7,
      'rate': 50.0,
      'color': Colors.green,
      'icon': Icons.chat_bubble_rounded,
    },
    {
      'name': 'Merak Uyandıran',
      'sent': 10,
      'replies': 4,
      'rate': 40.0,
      'color': Colors.purple,
      'icon': Icons.psychology_rounded,
    },
    {
      'name': 'Pozitif Enerji',
      'sent': 6,
      'replies': 2,
      'rate': 33.3,
      'color': Colors.amber,
      'icon': Icons.wb_sunny_rounded,
    },
    {
      'name': 'ArayışVIPs Soft Mention',
      'sent': 3,
      'replies': 0,
      'rate': 0.0,
      'color': Colors.orange,
      'icon': Icons.verified_rounded,
    },
  ];

  final List<Map<String, dynamic>> _liveFeed = [
    {
      'bot': 'YayınCı-Lara',
      'group': 'Sohbet & Muhabbet VIP',
      'time': '3 dk önce',
      'message': 'Bugün nasıl geçiyor gününüz? 😊',
      'reply': 'Harika geçiyor Lara, sen nasılsın?',
      'latency': '28s',
      'hasReply': true,
    },
    {
      'bot': 'Geisha',
      'group': 'İstanbul Gece Hayatı',
      'time': '12 dk önce',
      'message': 'Bu grupta ilginç konular konuşuluyor mu? 🤔',
      'reply': 'Bazen güzel konular açılıyor, yeni misin?',
      'latency': '45s',
      'hasReply': true,
    },
    {
      'bot': 'BabaGAVAT',
      'group': 'Kripto Sohbet Grubu',
      'time': '25 dk önce',
      'message': 'Fotoğraf paylaşımı yapıyor muyuz? 📸',
      'reply': null,
      'latency': null,
      'hasReply': false,
    },
  ];

  Future<void> _refreshData() async {
    setState(() => _isLoading = true);
    await Future.delayed(const Duration(milliseconds: 800));
    if (mounted) {
      setState(() => _isLoading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(
        title: const Row(
          children: [
            Icon(Icons.auto_awesome, color: Colors.amber),
            SizedBox(width: 8),
            Text('Conversation Analytics'),
          ],
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: _refreshData,
            tooltip: 'Yenile',
          ),
        ],
      ),
      body: _isLoading
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _refreshData,
              child: SingleChildScrollView(
                physics: const AlwaysScrollableScrollPhysics(),
                padding: const EdgeInsets.all(16.0),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    _buildPeakHoursBadge(theme),
                    const SizedBox(height: 16),
                    _buildOverviewCards(theme),
                    const SizedBox(height: 24),
                    _buildCategorySection(theme),
                    const SizedBox(height: 24),
                    _buildLiveFeedSection(theme),
                  ],
                ),
              ),
            ),
    );
  }

  Widget _buildPeakHoursBadge(ThemeData theme) {
    final isPeak = _stats['is_peak_hours'] as bool;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
      decoration: BoxDecoration(
        color: isPeak ? Colors.orange.withOpacity(0.15) : Colors.grey.withOpacity(0.15),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(
          color: isPeak ? Colors.orange : Colors.grey,
          width: 1.2,
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            isPeak ? Icons.local_fire_department_rounded : Icons.nights_stay_rounded,
            color: isPeak ? Colors.orange : Colors.grey,
            size: 20,
          ),
          const SizedBox(width: 8),
          Text(
            isPeak
                ? '🔥 PEAK HOURS AKTİF (19:00 - 22:00) | Yüksek Etkileşim Modu'
                : '🌙 Standart Saatler | Doğal Aralık Pacing Modu',
            style: TextStyle(
              fontWeight: FontWeight.bold,
              color: isPeak ? Colors.orange.shade800 : Colors.grey.shade700,
              fontSize: 13,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildOverviewCards(ThemeData theme) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final crossAxisCount = constraints.maxWidth > 700 ? 4 : 2;
        return GridView.count(
          crossAxisCount: crossAxisCount,
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          crossAxisSpacing: 12,
          mainAxisSpacing: 12,
          childAspectRatio: 1.45,
          children: [
            _buildStatCard(
              title: 'Reply Rate',
              value: '%${_stats['reply_rate']}',
              subtitle: '${_stats['total_replies']}/${_stats['total_sent']} Yanıt',
              icon: Icons.reply_all_rounded,
              color: Colors.green,
            ),
            _buildStatCard(
              title: 'Ort. Yanıt Hızı',
              value: '${_stats['avg_latency']}s',
              subtitle: 'Hızlı Geri Dönüş',
              icon: Icons.timer_rounded,
              color: Colors.blue,
            ),
            _buildStatCard(
              title: 'Engagement Skoru',
              value: '${_stats['avg_engagement']}',
              subtitle: 'Doğal Sohbet İndeksi',
              icon: Icons.trending_up_rounded,
              color: Colors.purple,
            ),
            _buildStatCard(
              title: 'Ban Risk İndeksi',
              value: '${_stats['ban_risk']}',
              subtitle: 'Askeri Seviye Güvenli (<0.30)',
              icon: Icons.security_rounded,
              color: Colors.teal,
            ),
          ],
        );
      },
    );
  }

  Widget _buildStatCard({
    required String title,
    required String value,
    required String subtitle,
    required IconData icon,
    required Color color,
  }) {
    return Card(
      elevation: 2,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      child: Padding(
        padding: const EdgeInsets.all(12.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(
                  title,
                  style: const TextStyle(fontSize: 13, color: Colors.grey),
                ),
                Icon(icon, color: color, size: 22),
              ],
            ),
            Text(
              value,
              style: TextStyle(
                fontSize: 22,
                fontWeight: FontWeight.bold,
                color: color,
              ),
            ),
            Text(
              subtitle,
              style: const TextStyle(fontSize: 11, color: Colors.grey),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildCategorySection(ThemeData theme) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            const Icon(Icons.category_rounded, size: 20),
            const SizedBox(width: 8),
            Text(
              'Kategori Bazlı Yanıt Performansı',
              style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
            ),
          ],
        ),
        const SizedBox(height: 12),
        Card(
          elevation: 1,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
          child: Padding(
            padding: const EdgeInsets.all(16.0),
            child: Column(
              children: _categoryData.map((cat) {
                final rate = cat['rate'] as double;
                final color = cat['color'] as Color;
                return Padding(
                  padding: const EdgeInsets.symmetric(vertical: 8.0),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          Row(
                            children: [
                              Icon(cat['icon'] as IconData, size: 18, color: color),
                              const SizedBox(width: 8),
                              Text(
                                cat['name'] as String,
                                style: const TextStyle(fontWeight: FontWeight.w600),
                              ),
                            ],
                          ),
                          Text(
                            '%${rate.toStringAsFixed(1)} (${cat['replies']}/${cat['sent']})',
                            style: TextStyle(fontWeight: FontWeight.bold, color: color),
                          ),
                        ],
                      ),
                      const SizedBox(height: 6),
                      ClipRRect(
                        borderRadius: BorderRadius.circular(6),
                        child: LinearProgressIndicator(
                          value: rate / 100.0,
                          minHeight: 8,
                          backgroundColor: Colors.grey.withOpacity(0.2),
                          color: color,
                        ),
                      ),
                    ],
                  ),
                );
              }).toList(),
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildLiveFeedSection(ThemeData theme) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Row(
              children: [
                const Icon(Icons.stream_rounded, size: 20),
                const SizedBox(width: 8),
                Text(
                  'Canlı Sohbet & Yanıt Akışı (Live Feed)',
                  style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
                ),
              ],
            ),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
              decoration: BoxDecoration(
                color: Colors.red.withOpacity(0.15),
                borderRadius: BorderRadius.circular(12),
              ),
              child: const Row(
                children: [
                  CircleAvatar(radius: 4, backgroundColor: Colors.red),
                  SizedBox(width: 6),
                  Text(
                    'LIVE',
                    style: TextStyle(color: Colors.red, fontWeight: FontWeight.bold, fontSize: 11),
                  ),
                ],
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),
        Card(
          elevation: 1,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
          child: ListView.separated(
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            itemCount: _liveFeed.length,
            separatorBuilder: (_, __) => const Divider(height: 1),
            itemBuilder: (context, index) {
              final item = _liveFeed[index];
              final hasReply = item['hasReply'] as bool;
              return ListTile(
                leading: CircleAvatar(
                  backgroundColor: hasReply ? Colors.green.shade100 : Colors.grey.shade200,
                  child: Icon(
                    hasReply ? Icons.mark_chat_read_rounded : Icons.pending_rounded,
                    color: hasReply ? Colors.green.shade700 : Colors.grey.shade600,
                  ),
                ),
                title: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Text(
                      '${item['bot']} ➔ ${item['group']}',
                      style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13),
                    ),
                    Text(
                      item['time'] as String,
                      style: const TextStyle(color: Colors.grey, fontSize: 11),
                    ),
                  ],
                ),
                subtitle: Padding(
                  padding: const EdgeInsets.only(top: 4.0),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '💬 "${item['message']}"',
                        style: const TextStyle(fontSize: 13),
                      ),
                      if (hasReply) ...[
                        const SizedBox(height: 4),
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                          decoration: BoxDecoration(
                            color: Colors.green.withOpacity(0.08),
                            borderRadius: BorderRadius.circular(6),
                          ),
                          child: Text(
                            '🎯 Yanıt (${item['latency']}): "${item['reply']}"',
                            style: TextStyle(
                              fontSize: 12,
                              color: Colors.green.shade800,
                              fontWeight: FontWeight.w500,
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              );
            },
          ),
        ),
      ],
    );
  }
}
