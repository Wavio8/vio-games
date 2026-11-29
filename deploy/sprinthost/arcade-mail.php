<?php
declare(strict_types=1);

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

function finish(int $status): void
{
    http_response_code($status);
    echo $status === 200 ? '{"ok":true}' : '{"ok":false}';
    exit;
}

if (empty($_SERVER['HTTPS']) || $_SERVER['HTTPS'] === 'off') {
    finish(403);
}
if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    header('Allow: POST');
    finish(405);
}

$configPath = dirname(__DIR__) . '/arcade-mail.local.php';
if (!is_readable($configPath)) {
    finish(503);
}
$config = require $configPath;
$secret = $config['secret'] ?? '';
$sender = $config['from'] ?? '';
if (!is_string($secret) || strlen($secret) < 32 || !is_string($sender) || !filter_var($sender, FILTER_VALIDATE_EMAIL)) {
    finish(503);
}
if (!hash_equals($secret, $_SERVER['HTTP_X_MAIL_RELAY_KEY'] ?? '')) {
    finish(401);
}
if (strtolower(trim(explode(';', $_SERVER['CONTENT_TYPE'] ?? '', 2)[0])) !== 'application/json') {
    finish(415);
}

$body = file_get_contents('php://input', false, null, 0, 2049);
if ($body === false || strlen($body) > 2048) {
    finish(413);
}
$payload = json_decode($body, true);
$recipient = $payload['to'] ?? '';
$code = $payload['code'] ?? '';
$ttlSeconds = $payload['ttl_seconds'] ?? 0;
if (!is_string($recipient) || strlen($recipient) > 254 || !filter_var($recipient, FILTER_VALIDATE_EMAIL) ||
    !is_string($code) || !preg_match('/\A[0-9]{6}\z/', $code) ||
    !is_int($ttlSeconds) || $ttlSeconds < 30 || $ttlSeconds > 900) {
    finish(400);
}

$subject = '=?UTF-8?B?' . base64_encode('Код входа в Vio Games') . '?=';
$message = "Ваш код входа: $code\nКод действует $ttlSeconds сек. и доступен для одного входа.\n"
    . "Если вы не запрашивали код, проигнорируйте письмо.";
$headers = [
    'From' => $sender,
    'MIME-Version' => '1.0',
    'Content-Type' => 'text/plain; charset=UTF-8',
    'Content-Transfer-Encoding' => '8bit',
];
finish(mail($recipient, $subject, $message, $headers) ? 200 : 503);
