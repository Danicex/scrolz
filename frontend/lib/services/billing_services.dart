// lib/services/billing_service.dart
import 'dart:io' show Platform;

import 'package:flutter/services.dart';
import 'package:purchases_flutter/purchases_flutter.dart';

import '../core/utils/api_helper.dart';

enum PurchaseOutcome { success, cancelled, pending }

class Wallet {
  const Wallet({required this.appUserId, required this.balance});

  final String appUserId;
  final int balance;
}

class BillingService {
  // Public Google key (goog_...). Safe in the app, unlike the secret key.
  static const _googleKey = String.fromEnvironment('REVENUECAT_GOOGLE_KEY');

  /// Balance comes from your backend.
  Future<Wallet> fetchWallet() async {
    final res = await ApiHelper.get<Wallet>(
      '/billing/me',
      showError: false,
      parser: (j) => Wallet(
        appUserId: j['app_user_id'] as String,
        balance: j['balance'] as int,
      ),
    );
    if (res.isFailure) throw Exception(res.error);
    return res.data!;
  }

  /// Call after every login, before showing the token shop.
  Future<void> init() async {
    if (!Platform.isAndroid) return; // Google only for now

    final wallet = await fetchWallet();
    if (await Purchases.isConfigured) {
      await Purchases.logIn(wallet.appUserId);
    } else {
      await Purchases.configure(
        PurchasesConfiguration(_googleKey)..appUserID = wallet.appUserId,
      );
    }
  }

  /// Token packs, with Google's localised prices.
  Future<List<Package>> fetchPacks() async {
    final offerings = await Purchases.getOfferings();
    return offerings.current?.availablePackages ?? [];
  }

  /// Opens the Google Play payment sheet.
  Future<PurchaseOutcome> buy(Package pack) async {
    try {
      await Purchases.purchase(PurchaseParams.package(pack));
      return PurchaseOutcome.success;
    } on PlatformException catch (e) {
      final code = PurchasesErrorHelper.getErrorCode(e);
      if (code == PurchasesErrorCode.purchaseCancelledError) {
        return PurchaseOutcome.cancelled;
      }
      if (code == PurchasesErrorCode.paymentPendingError) {
        return PurchaseOutcome.pending;
      }
      rethrow;
    }
  }

  /// Tokens can take a moment to arrive, so check a few times.
  Future<int> waitForNewBalance(int oldBalance) async {
    var balance = oldBalance;
    for (var i = 0; i < 5; i++) {
      balance = (await fetchWallet()).balance;
      if (balance > oldBalance) break;
      await Future<void>.delayed(const Duration(seconds: 2));
    }
    return balance;
  }
}