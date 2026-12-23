import 'package:flutter/material.dart';

void main() {
  runApp(const ResQAnBeeXFieldApp());
}

class ResQAnBeeXFieldApp extends StatelessWidget {
  const ResQAnBeeXFieldApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'ResQAnBeeX Field App',
      theme: ThemeData.dark(),
      home: Scaffold(
        appBar: AppBar(
          title: const Text('ResQAnBeeX Field Operations'),
        ),
        body: const Center(
          child: Text('Offline-First Rescuer & Commander Interface'),
        ),
      ),
    );
  }
}
