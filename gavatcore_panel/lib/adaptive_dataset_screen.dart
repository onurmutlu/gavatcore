import 'package:flutter/material.dart';

class AdaptiveDatasetScreen extends StatefulWidget {
  final Future<List<Map<String,dynamic>>> Function() load;
  final Future<void> Function(int,bool,bool) review;
  const AdaptiveDatasetScreen({super.key,required this.load,required this.review});
  @override
  State<AdaptiveDatasetScreen> createState()=>_AdaptiveDatasetScreenState();
}
class _AdaptiveDatasetScreenState extends State<AdaptiveDatasetScreen> {
  late Future<List<Map<String,dynamic>>> rows;
  bool busy=false;
  @override
  void initState(){super.initState();rows=widget.load();}
  Future<void> change(int id,bool approve) async {
    if(busy)return;
    setState(()=>busy=true);
    try {
      final confirmed=await showDialog<bool>(context:context,builder:(ctx)=>AlertDialog(
        title:Text(approve?'Gizlilik incelemesi':'Örneği sil'),
        content:Text(approve?'Örneği inceledim ve kişisel bilgi içermediğini doğruladım.':'Bu eğitim örneği silinecek.'),
        actions:[TextButton(onPressed:()=>Navigator.pop(ctx,false),child:const Text('Vazgeç')),
          TextButton(onPressed:()=>Navigator.pop(ctx,true),child:const Text('Onayla'))]));
      if(confirmed!=true || !mounted)return;
      await widget.review(id,approve,approve);
      if(mounted)setState(()=>rows=widget.load());
    } catch (_) {
      if(mounted)ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content:Text('İşlem başarısız')));
    } finally {if(mounted)setState(()=>busy=false);}
  }
  @override
  Widget build(BuildContext context)=>Scaffold(appBar:AppBar(title:const Text('Eğitim Veri Seti')),
    body:FutureBuilder<List<Map<String,dynamic>>>(future:rows,builder:(context,snapshot){
      if(snapshot.connectionState!=ConnectionState.done)return const Center(child:CircularProgressIndicator());
      if(snapshot.hasError)return Center(child:TextButton(onPressed:()=>setState(()=>rows=widget.load()),child:const Text('Tekrar dene')));
      final items=snapshot.data??[];
      if(items.isEmpty)return const Center(child:Text('Eğitim adayı yok'));
      return ListView(children:[for(final item in items) Card(child:ListTile(
        title:Text(item['input'].toString()),subtitle:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
          Text(item['output'].toString()),Text(item['approved']==1?'Onaylı':'İnceleme bekliyor'),
          Wrap(children:[if(item['approved']!=1) TextButton(onPressed:busy?null:()=>change(item['id'] as int,true),child:const Text('İncele ve onayla')),
          TextButton(onPressed:busy?null:()=>change(item['id'] as int,false),child:const Text('Sil'))])])) )]);
    }));
}
